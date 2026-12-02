"""Fetcher seguro do agente NSI: só http/https, nunca endereço interno.

O coletor precisa buscar páginas públicas. Este módulo garante que a única
coisa que sai do PC é um GET para um host público:

- aceita apenas ``http`` e ``https`` (``file://``, ``ftp://``, ``data:`` etc.
  são recusados);
- recusa ``localhost``, nomes com sufixo ``.local``/``.internal`` e QUALQUER
  endereço IP privado, loopback, link-local, multicast ou reservado — nos
  formatos IPv4 e IPv6;
- resolve o nome do host e confere os IPs resolvidos antes de abrir a conexão
  (o bloqueio é por IP, não só pelo nome, para não ser burlado por DNS);
- refaz a mesma checagem a cada redirecionamento, porque um host público pode
  apontar para ``127.0.0.1`` na resposta 302;
- segue um limite de redirecionamentos e um teto de bytes lidos.

Nada é escrito em disco e nenhum segredo é lido: a única entrada é a URL.
"""

from __future__ import annotations

import ipaddress
import logging
import re
import socket
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpcore
import httpx

logger = logging.getLogger(__name__)

MAX_REDIRECIONAMENTOS = 5
TAMANHO_MAXIMO_BYTES = 2_000_000
TAMANHO_PAGINA_VERIFICACAO = 60_000  # acima disso é uma página de verdade que só cita "captcha"

# Nomes que nunca saem para a internet, mesmo resolvendo para IP público.
NOMES_BLOQUEADOS = frozenset({
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
})

# Sufixos de nome internos (rede local, TLDs reservados, etc.).
SUFIXOS_BLOQUEADOS = (
    ".localhost",
    ".local",
    ".localdomain",
    ".internal",
    ".intranet",
    ".lan",
    ".home",
    ".home.arpa",
    ".corp",
    ".private",
)

# Hosts de serviço em nuvem que não devem ser alcançados pelo coletor.
SUFIXOS_METADATA = (
    ".metadata.google.internal",
    ".instance-data.ec2.internal",
)

# HTTP header é ASCII: o User-Agent não leva acento.
USER_AGENT_PADRAO = "apex-zero-nsi/1.0 (+agente local de analise de ofertas)"


# Motivo de cada falha (a interface e o Radar decidem o que fazer com ele).
MOTIVO_CONEXAO = "conexao"
MOTIVO_TIMEOUT = "timeout"
MOTIVO_REDE = "rede"
MOTIVO_LIMITE_REDIRECIONAMENTO = "redirecionamentos"
MOTIVO_GRANDE_DEMAIS = "grande_demais"
MOTIVO_BLOQUEADO = "bloqueado"
MOTIVO_LIMITE = "limite"
MOTIVO_CAPTCHA = "captcha"
MOTIVO_NAO_ENCONTRADO = "nao_encontrado"
MOTIVO_ERRO_SERVIDOR = "erro_servidor"
MOTIVO_HTTP = "http"
MOTIVOS_DE_BLOQUEIO = frozenset({MOTIVO_BLOQUEADO, MOTIVO_LIMITE, MOTIVO_CAPTCHA})

HTTP_PROIBIDO, HTTP_NAO_ENCONTRADO, HTTP_MUITAS = 403, 404, 429
HTTP_ERRO_SERVIDOR_MIN, HTTP_ERRO_SERVIDOR_MAX = 500, 599
MARCAS_CAPTCHA = (
    "captcha", "cf-challenge", "challenge-platform", "just a moment...", "attention required",
    "verify you are human", "verifique se você é humano", "are you a robot",
)
MAX_CARACTERES_CAPTCHA = 4000  # páginas de verificação são curtas; só o começo é lido

MENSAGENS_MOTIVO = {
    MOTIVO_BLOQUEADO: "O site recusou o acesso automático (HTTP 403). A análise não tenta contornar bloqueio: "
                      "abra o link no navegador e anote o que viu nas observações.",
    MOTIVO_LIMITE: "O site limitou o acesso (HTTP 429: muitas requisições). Tente de novo mais tarde.",
    MOTIVO_CAPTCHA: "O site pediu verificação humana (captcha). A análise não tenta contornar: "
                    "abra o link no navegador e anote o que viu nas observações.",
    MOTIVO_NAO_ENCONTRADO: "Página não encontrada (HTTP 404). Confira o link.",
    MOTIVO_ERRO_SERVIDOR: "O site está com erro no servidor (HTTP {status}). Tente de novo mais tarde.",
    MOTIVO_HTTP: "A página respondeu HTTP {status}.",
}


class UrlInvalida(ValueError):
    """A URL não é http/https ou aponta para dentro da rede."""


class HostNaoResolvido(UrlInvalida):
    """O nome do site não resolve (DNS): link errado ou sem internet."""


class ErroFetcher(RuntimeError):
    """Falha ao buscar a página (rede, status HTTP ou limite)."""

    def __init__(self, mensagem: str, motivo: str = MOTIVO_REDE) -> None:
        super().__init__(mensagem)
        self.motivo = motivo


def diagnosticar_resposta(status: int, texto: str) -> str | None:
    """Motivo de uma resposta que não serve como página (ou ``None`` se serve)."""
    conteudo = texto or ""
    inicio = conteudo[:MAX_CARACTERES_CAPTCHA].lower()
    if len(conteudo) < TAMANHO_PAGINA_VERIFICACAO and any(marca in inicio for marca in MARCAS_CAPTCHA):
        return MOTIVO_CAPTCHA
    if 200 <= status < 300:
        return None
    if status == HTTP_PROIBIDO:
        return MOTIVO_BLOQUEADO
    if status == HTTP_MUITAS:
        return MOTIVO_LIMITE
    if status == HTTP_NAO_ENCONTRADO:
        return MOTIVO_NAO_ENCONTRADO
    if HTTP_ERRO_SERVIDOR_MIN <= status <= HTTP_ERRO_SERVIDOR_MAX:
        return MOTIVO_ERRO_SERVIDOR
    return MOTIVO_HTTP


def mensagem_motivo(motivo: str, status: int = 0) -> str:
    return MENSAGENS_MOTIVO.get(motivo, MENSAGENS_MOTIVO[MOTIVO_HTTP]).format(status=status)


@dataclass(slots=True)
class RespostaPagina:
    """Uma página buscada, com os dados que o coletor precisa."""

    url: str
    url_final: str
    status: int
    texto: str
    headers: dict[str, str] = field(default_factory=dict)
    redirecionamentos: list[str] = field(default_factory=list)
    truncado: bool = False

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    def to_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "url_final": self.url_final,
            "status": self.status,
            "headers": dict(self.headers),
            "redirecionamentos": list(self.redirecionamentos),
            "truncado": self.truncado,
        }


def normalizar_url(url: str) -> str:
    """Limpa e valida a forma da URL (sem checar a rede ainda)."""

    bruto = (url or "").strip()
    if not bruto:
        raise UrlInvalida("URL vazia.")

    # O esquema é conferido ANTES de qualquer normalização: "data:text/html,..."
    # e "javascript:alert(1)" não podem virar "https://data:text/html,...".
    if ":" in bruto:
        prefixo = bruto.split(":", 1)[0].lower()
        if prefixo and all(caractere.isalnum() or caractere in "+-." for caractere in prefixo):
            if prefixo not in ("http", "https"):
                raise UrlInvalida(
                    f"Esquema não permitido: {prefixo!r}. Use http ou https."
                )

    if "://" not in bruto:
        bruto = f"https://{bruto}"
    partes = urlsplit(bruto)
    esquema = partes.scheme.lower()
    if esquema not in ("http", "https"):
        raise UrlInvalida(f"Esquema não permitido: {esquema!r}. Use http ou https.")
    if not partes.hostname:
        raise UrlInvalida("A URL não tem host.")
    return urlunsplit((esquema, partes.netloc, partes.path or "/", partes.query, ""))


def _host_bloqueado_por_nome(host: str) -> str | None:
    """Motivo do bloqueio por nome, ou ``None`` se o nome parece público."""

    host = host.strip().lower().rstrip(".")
    if not host:
        return "host vazio"
    if host in NOMES_BLOQUEADOS:
        return f"nome reservado: {host}"
    for sufixo in SUFIXOS_BLOQUEADOS:
        if host.endswith(sufixo):
            return f"nome de rede interna: {host}"
    for sufixo in SUFIXOS_METADATA:
        if host.endswith(sufixo):
            return f"endereço de metadados de nuvem: {host}"
    return None


def ip_e_interno(ip: str) -> bool:
    """Diz se o IP é de rede interna (loopback, privado, link-local, etc.)."""

    try:
        endereco = ipaddress.ip_address(ip)
    except ValueError:
        return True
    if isinstance(endereco, ipaddress.IPv6Address):
        # ::ffff:127.0.0.1 e 2002:7f00:1:: carregam um IPv4 por dentro: vale o de dentro.
        embutido = endereco.ipv4_mapped or endereco.sixtofour
        if embutido is not None:
            return ip_e_interno(str(embutido))
    return bool(
        not endereco.is_global  # cobre privado, loopback, link-local, reservado e 100.64.0.0/10
        or endereco.is_private
        or endereco.is_loopback
        or endereco.is_link_local
        or endereco.is_multicast
        or endereco.is_reserved
        or endereco.is_unspecified
    )


def _resolver(host: str) -> list[str]:
    """Resolve o host. Falha de DNS devolve lista vazia (o chamador decide)."""

    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        return []
    return sorted({str(info[4][0]) for info in infos})


def checar_forma_url(url: str) -> str:
    """Validação sem rede (para a interface): forma, esquema, nome e IP literal.

    Devolve a URL normalizada ou levanta ``UrlInvalida``. A checagem de DNS
    continua no fetcher, na hora de buscar.
    """

    normalizada = normalizar_url(url)
    host = urlsplit(normalizada).hostname or ""
    motivo = _host_bloqueado_por_nome(host)
    if motivo:
        raise UrlInvalida(f"URL bloqueada ({motivo}).")
    try:
        endereco = ipaddress.ip_address(host)
    except ValueError:
        if "." not in host:
            raise UrlInvalida(f"Host sem domínio: {host!r}.") from None
        return normalizada
    if ip_e_interno(endereco.compressed):
        raise UrlInvalida(f"URL bloqueada (IP interno: {endereco.compressed}).")
    return normalizada


def checar_url_publica(url: str, resolver: Any | None = None) -> str:
    """Valida a URL e devolve a versão normalizada. Levanta ``UrlInvalida``.

    ``resolver`` é injetável para teste: recebe o host e devolve a lista de
    IPs. O padrão é a resolução real do sistema.
    """

    normalizada = normalizar_url(url)
    host = urlsplit(normalizada).hostname or ""

    motivo = _host_bloqueado_por_nome(host)
    if motivo:
        raise UrlInvalida(f"URL bloqueada ({motivo}).")

    try:
        endereco = ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if ip_e_interno(endereco.compressed):
            raise UrlInvalida(f"URL bloqueada (IP interno: {endereco.compressed}).")
        return normalizada

    resolvidos = (resolver or _resolver)(host)
    if not resolvidos:
        raise HostNaoResolvido(
            f"Não encontrei o site {host!r}: o nome não resolve. Confira o link ou a sua conexão com a internet."
        )
    internos = [ip for ip in resolvidos if ip_e_interno(ip)]
    if internos:
        raise UrlInvalida(
            f"URL bloqueada ({host} resolve para endereço interno: {', '.join(internos)})."
        )
    return normalizada


def _ips_publicos(host: str, resolver: Any | None) -> list[str]:
    """Resolve e confere: devolve os IPs públicos ou levanta (interno / não resolve)."""
    try:
        literal = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        resolvidos = (resolver or _resolver)(host)
    else:
        resolvidos = [literal.compressed]
    if not resolvidos:
        raise HostNaoResolvido(
            f"Não encontrei o site {host!r}: o nome não resolve. Confira o link ou a sua conexão com a internet."
        )
    internos = [ip for ip in resolvidos if ip_e_interno(ip)]
    if internos:
        raise UrlInvalida(
            f"URL bloqueada ({host} resolve para endereço interno na hora da conexão: {', '.join(internos)})."
        )
    return list(resolvidos)


class BackendSeguro(httpcore.NetworkBackend):
    """Rede do httpcore que só conecta em IP público, checado no momento da conexão.

    Resolve o nome de novo, recusa se QUALQUER IP for interno e conecta direto
    no IP checado: um DNS que muda entre a validação da URL e a conexão (DNS
    rebinding) não leva a busca para a rede local. O TLS continua usando o
    nome do site (SNI e certificado), porque o httpcore passa o nome à parte.
    """

    def __init__(self, resolver: Any | None = None, interno: httpcore.NetworkBackend | None = None) -> None:
        self._resolver = resolver
        self._interno = interno or httpcore.SyncBackend()

    def connect_tcp(self, host: str, port: int, timeout: float | None = None, local_address: str | None = None,
                    socket_options: Any = None) -> httpcore.NetworkStream:
        ultimo: Exception | None = None
        for ip in _ips_publicos(host, self._resolver):
            try:
                return self._interno.connect_tcp(ip, port, timeout=timeout, local_address=local_address,
                                                 socket_options=socket_options)
            except httpcore.ConnectError as exc:  # tenta o próximo IP público do mesmo nome
                ultimo = exc
        raise ultimo or httpcore.ConnectError(f"Não consegui conectar a {host}.")

    def connect_unix_socket(self, path: str, timeout: float | None = None,
                            socket_options: Any = None) -> httpcore.NetworkStream:
        raise UrlInvalida("Conexão por socket local não é permitida.")

    def sleep(self, seconds: float) -> None:
        self._interno.sleep(seconds)


class TransporteSeguro(httpx.HTTPTransport):
    """Transporte do httpx com o pool montado sobre o :class:`BackendSeguro` (sem proxy, HTTP/1.1)."""

    def __init__(self, resolver: Any | None = None, interno: httpcore.NetworkBackend | None = None) -> None:
        super().__init__(trust_env=False)
        # httpx 0.28 não expõe o backend de rede no construtor: o pool é refeito com o backend seguro.
        self._pool = httpcore.ConnectionPool(
            ssl_context=httpx.create_ssl_context(),
            network_backend=BackendSeguro(resolver, interno),
            http1=True,
            http2=False,
        )


class FetcherSeguro:
    """GET em páginas públicas, com bloqueio de rede interna em cada salto e na conexão."""

    def __init__(
        self,
        *,
        timeout: float = 15.0,
        user_agent: str = USER_AGENT_PADRAO,
        max_bytes: int = TAMANHO_MAXIMO_BYTES,
        max_redirecionamentos: int = MAX_REDIRECIONAMENTOS,
        transporte: Any | None = None,
        resolver: Any | None = None,
        backend_interno: httpcore.NetworkBackend | None = None,
    ) -> None:
        self.timeout = timeout
        self.user_agent = user_agent
        self.max_bytes = max_bytes
        self.max_redirecionamentos = max_redirecionamentos
        self._transporte = transporte
        self._resolver = resolver
        self._backend_interno = backend_interno

    def _cliente(self) -> httpx.Client:
        if self._transporte is not None:
            return httpx.Client(
                transport=self._transporte,
                timeout=self.timeout,
                follow_redirects=False,
                headers={"User-Agent": self.user_agent},
            )
        return httpx.Client(
            transport=TransporteSeguro(self._resolver, self._backend_interno),
            timeout=self.timeout,
            follow_redirects=False,
            trust_env=False,
            headers={"User-Agent": self.user_agent},
        )

    def buscar(self, url: str) -> RespostaPagina:
        """Busca uma página pública e devolve o HTML.

        Erros de rede viram ``ErroFetcher`` (nunca exceção solta para o
        chamador). ``UrlInvalida`` continua valendo para URL bloqueada, porque
        é um erro de entrada do dono, não uma falha de rede.
        """

        atual = checar_url_publica(url, self._resolver)
        redirecionamentos: list[str] = []

        with self._cliente() as cliente:
            for _ in range(self.max_redirecionamentos + 1):
                resposta, corpo = self._get(cliente, atual)
                if resposta.is_redirect:
                    redirecionamentos.append(atual)
                    atual = self._destino(atual, resposta.headers.get("location", ""))
                    continue
                return self._pagina(url, atual, resposta, corpo, redirecionamentos)

        raise ErroFetcher(
            f"Mais de {self.max_redirecionamentos} redirecionamentos em {url}.", MOTIVO_LIMITE_REDIRECIONAMENTO
        )

    def _get(self, cliente: httpx.Client, url: str) -> tuple[httpx.Response, bytes]:
        """GET lendo no máximo ``max_bytes + 1`` (página gigante não enche a memória)."""
        host = urlsplit(url).hostname or url
        try:
            with cliente.stream("GET", url) as resposta:
                if resposta.is_redirect:
                    return resposta, b""
                partes: list[bytes] = []
                total = 0
                for bloco in resposta.iter_bytes():
                    partes.append(bloco)
                    total += len(bloco)
                    if total > self.max_bytes:
                        break
                return resposta, b"".join(partes)
        except httpx.TimeoutException as exc:
            raise ErroFetcher(
                f"O site {host} não respondeu em {self.timeout:g} s (lento ou fora do ar).", MOTIVO_TIMEOUT
            ) from exc
        except httpx.ConnectError as exc:
            raise ErroFetcher(
                f"Não consegui conectar a {host}: sem internet ou o site está fora do ar.", MOTIVO_CONEXAO
            ) from exc
        except httpx.HTTPError as exc:
            raise ErroFetcher(f"Falha de rede ao buscar {host}: {exc}", MOTIVO_REDE) from exc

    def _destino(self, atual: str, location: str) -> str:
        """Próximo salto do redirecionamento, já checado (relativo resolvido contra a URL atual)."""
        if not location:
            raise ErroFetcher(f"Redirecionamento sem Location em {atual}.", MOTIVO_HTTP)
        destino = urljoin(atual, location.strip())
        try:
            # O bloqueio é refeito no destino: um host público pode redirecionar para 127.0.0.1.
            return checar_url_publica(destino, self._resolver)
        except UrlInvalida as exc:
            raise UrlInvalida(
                f"O site redirecionou para um endereço não permitido e a busca foi recusada por segurança ({exc})"
            ) from exc

    def _pagina(self, url: str, atual: str, resposta: httpx.Response, corpo: bytes,
                redirecionamentos: list[str]) -> RespostaPagina:
        truncado = len(corpo) > self.max_bytes
        if truncado:
            corpo = corpo[: self.max_bytes]
        texto = corpo.decode(resposta.encoding or "utf-8", errors="replace")
        return RespostaPagina(
            url=url,
            url_final=atual,
            status=resposta.status_code,
            texto=texto,
            headers={k.lower(): v for k, v in resposta.headers.items()},
            redirecionamentos=redirecionamentos,
            truncado=truncado,
        )


# ===== atalhos usados pelos testes =====

_PADRAO_URL = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)


def extrair_urls(texto: str) -> list[str]:
    """Pega URLs http/https de um texto solto, sem duplicar."""

    achadas: list[str] = []
    for bruto in _PADRAO_URL.findall(texto or ""):
        limpo = bruto.rstrip(".,;:!?)]}'\"")
        if limpo not in achadas:
            achadas.append(limpo)
    return achadas
