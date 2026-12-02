"""ENTRADA DE OFERTAS: as fontes ativas e a caixa de entrada do dono.

Duas peças:

1. ``config/fontes_ofertas.yaml`` — as fontes que o agente consulta para
   achar ofertas: Biblioteca de Anúncios da Meta, Google Ads Transparency
   Center, TikTok Creative Center e marketplaces públicos de infoproduto.
   Cada fonte declara **como** ela é acessada. Quando a fonte exige login ou
   bloqueia o acesso automatizado, a forma de acesso é a colagem manual de URL
   pelo dono — e isso fica registrado no relatório final.
2. ``escritorio/dados/ofertas_inbox.txt`` — a caixa de entrada: uma URL por
   linha. O dono cola o link do anúncio que achou e o agente roda a análise
   nele.

O arquivo de inbox é texto puro (uma URL por linha). Linha vazia e linha
começando com ``#`` são ignoradas. URL inválida vira erro de leitura (dado),
não exceção.

Nenhuma credencial entra em nenhum dos dois arquivos.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..ia.nsi_fetcher import extrair_urls, normalizar_url
from .nsi_estimador import ErroConfigEstimativas, parse_estimativas_yaml

logger = logging.getLogger(__name__)

CAMINHO_FONTES_PADRAO = Path(__file__).resolve().parents[2] / "config" / "fontes_ofertas.yaml"
CAMINHO_INBOX_PADRAO = Path(__file__).resolve().parents[1] / "dados" / "ofertas_inbox.txt"

# Como cada fonte é acessada quando não há automação possível.
ACESSO_MANUAL = "colagem manual de URL pelo dono"
ACESSO_AUTOMATICO = "acesso automatizado local"


@dataclass(slots=True)
class FonteOferta:
    """Uma fonte de ofertas e como ela é acessada."""

    id: str
    nome: str
    url: str
    metodo: str = ACESSO_MANUAL
    ativa: bool = True
    exige_login: bool = False
    bloqueia_automacao: bool = False
    observacao: str = ""

    @property
    def acessivel_por_automacao(self) -> bool:
        return self.ativa and not self.exige_login and not self.bloqueia_automacao

    def descricao_acesso(self) -> str:
        """A frase que vai para o relatório: como esta fonte foi acessada."""

        if not self.ativa:
            return f"{self.nome}: inativa na configuração."
        if self.acessivel_por_automacao:
            return f"{self.nome}: {self.metodo} ({self.url})."
        motivo = "exige login" if self.exige_login else "bloqueia acesso automatizado"
        return (
            f"{self.nome}: {motivo} — {ACESSO_MANUAL} ({self.url}). "
            f"Detalhe: {self.observacao or 'sem detalhe extra'}."
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "nome": self.nome,
            "url": self.url,
            "metodo": self.metodo,
            "ativa": self.ativa,
            "exige_login": self.exige_login,
            "bloqueia_automacao": self.bloqueia_automacao,
            "observacao": self.observacao,
            "acessivel_por_automacao": self.acessivel_por_automacao,
        }


@dataclass(slots=True)
class ResultadoInbox:
    """A leitura da caixa de entrada de ofertas."""

    urls: list[str] = field(default_factory=list)
    invalidas: list[str] = field(default_factory=list)
    erros: list[str] = field(default_factory=list)
    caminho: str = ""
    existe: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "urls": list(self.urls),
            "invalidas": list(self.invalidas),
            "erros": list(self.erros),
            "caminho": self.caminho,
            "existe": self.existe,
        }


@dataclass(slots=True)
class FontesOferta:
    """As fontes de ofertas carregadas do YAML."""

    fontes: list[FonteOferta] = field(default_factory=list)
    caminho: str = ""
    erros: list[str] = field(default_factory=list)

    @property
    def ativas(self) -> list[FonteOferta]:
        return [fonte for fonte in self.fontes if fonte.ativa]

    @property
    def manuais(self) -> list[FonteOferta]:
        """Fontes ativas que só o dono consegue acessar."""

        return [fonte for fonte in self.fontes if fonte.ativa and not fonte.acessivel_por_automacao]

    def por_id(self, identificador: str) -> FonteOferta | None:
        alvo = identificador.strip().lower()
        for fonte in self.fontes:
            if fonte.id.strip().lower() == alvo:
                return fonte
        return None

    def linhas_de_acesso(self) -> list[str]:
        """A seção 'Como cada fonte foi acessada' do relatório."""

        if not self.fontes:
            return [
                "Fontes de ofertas: indisponível — nenhum arquivo de fontes foi carregado.",
            ]
        return [fonte.descricao_acesso() for fonte in self.fontes]

    def to_dict(self) -> dict[str, Any]:
        return {
            "fontes": [fonte.to_dict() for fonte in self.fontes],
            "caminho": self.caminho,
            "erros": list(self.erros),
        }


# ===================================================================== fontes

def carregar_fontes_ofertas(caminho: Path | str | None = None) -> FontesOferta:
    """Lê ``config/fontes_ofertas.yaml``. Arquivo ausente → erro explícito."""

    alvo = Path(caminho) if caminho is not None else CAMINHO_FONTES_PADRAO
    resultado = FontesOferta(caminho=str(alvo))
    if not alvo.exists():
        resultado.erros.append(f"Arquivo de fontes de ofertas não encontrado: {alvo}")
        return resultado
    try:
        texto = alvo.read_text(encoding="utf-8")
    except OSError as exc:
        resultado.erros.append(f"Erro lendo {alvo}: {exc}")
        return resultado

    try:
        dados = parse_estimativas_yaml(texto)
    except ErroConfigEstimativas as exc:
        resultado.erros.append(f"Arquivo de fontes inválido: {exc}")
        return resultado

    for chave, valor in dados.items():
        if not isinstance(valor, dict):
            resultado.erros.append(f"Fonte {chave!r}: esperado um bloco com sub-propriedades.")
            continue
        identificador = str(valor.get("id", chave) or chave).strip()
        nome = str(valor.get("nome", identificador) or identificador).strip()
        url = str(valor.get("url", "") or "").strip()
        metodo = str(valor.get("metodo", ACESSO_MANUAL) or ACESSO_MANUAL).strip()
        ativa = bool(valor.get("ativa", True))
        exige_login = bool(valor.get("exige_login", False))
        bloqueia = bool(valor.get("bloqueia_automacao", False))
        observacao = str(valor.get("observacao", "") or "").strip()

        if not url:
            resultado.erros.append(f"Fonte {identificador!r}: sem URL — o endereço é obrigatório.")
            continue

        resultado.fontes.append(FonteOferta(
            id=identificador,
            nome=nome,
            url=url,
            metodo=metodo,
            ativa=ativa,
            exige_login=exige_login,
            bloqueia_automacao=bloqueia,
            observacao=observacao,
        ))
    return resultado


# ===================================================================== inbox

def ler_inbox_ofertas(caminho: Path | str | None = None) -> ResultadoInbox:
    """Lê a caixa de entrada: uma URL por linha.

    Linha vazia ou começada em ``#`` é ignorada. URL inválida vai para
    ``invalidas`` (dado), não para exceção.
    """

    alvo = Path(caminho) if caminho is not None else CAMINHO_INBOX_PADRAO
    resultado = ResultadoInbox(caminho=str(alvo))
    if not alvo.exists():
        resultado.erros.append(
            f"Caixa de entrada de ofertas não encontrada: {alvo}. "
            "Crie o arquivo com uma URL por linha para o agente consumir."
        )
        return resultado

    resultado.existe = True
    try:
        texto = alvo.read_text(encoding="utf-8")
    except OSError as exc:
        resultado.erros.append(f"Erro lendo {alvo}: {exc}")
        return resultado

    for numero, linha in enumerate(texto.splitlines(), start=1):
        limpa = linha.strip()
        if not limpa or limpa.startswith("#"):
            continue
        try:
            normalizada = normalizar_url(limpa)
        except ValueError as exc:
            resultado.invalidas.append(f"linha {numero}: {limpa} ({exc})")
            continue
        if normalizada not in resultado.urls:
            resultado.urls.append(normalizada)

    return resultado


def urls_do_texto(texto: str) -> list[str]:
    """Pega URLs de um texto solto (usado quando o dono cola link no chat)."""

    achadas: list[str] = []
    for bruta in extrair_urls(texto or ""):
        try:
            normalizada = normalizar_url(bruta)
        except ValueError:
            continue
        if normalizada not in achadas:
            achadas.append(normalizada)
    return achadas


# ===================================================================== integração

def candidatas_do_inbox(
    inbox: ResultadoInbox,
    *,
    maximo: int = 20,
) -> list[dict[str, str]]:
    """Transforma as URLs da inbox em candidatos para o pipeline de ofertas.

    Só o que dá para saber sem abrir a página: a URL e a origem ("inbox").
    O resto (preço, comissão, nicho) é preenchido pela análise NSI.
    """

    return [
        {"source_url": url, "origem": "inbox", "posicao": str(indice + 1)}
        for indice, url in enumerate(inbox.urls[:maximo])
    ]


def relatorio_fontes(
    fontes: FontesOferta,
    inbox: ResultadoInbox,
    *,
    extra: list[str] | None = None,
) -> list[str]:
    """Monta as linhas de 'Como cada fonte foi acessada' para o relatório.

    Inclui a oferta analisada (via ``extra``), cada fonte do YAML e a caixa
    de entrada.
    """

    linhas: list[str] = []
    for linha in extra or []:
        linhas.append(linha)
    linhas.extend(fontes.linhas_de_acesso())
    if inbox.existe:
        linhas.append(
            f"Caixa de entrada do dono ({inbox.caminho}): {len(inbox.urls)} URL(s) lida(s) "
            f"por linha; {len(inbox.invalidas)} linha(s) inválida(s)."
        )
    else:
        linhas.append(
            f"Caixa de entrada do dono ({inbox.caminho}): indisponível — arquivo não encontrado. "
            "O dono pode colar o link do anúncio direto no chat."
        )
    return linhas


# ===================================================================== fachada

@dataclass(slots=True)
class EntradaOfertas:
    """As fontes ativas e a caixa de entrada, prontas para o relatório.

    A fachada existe para o pipeline ter um único ponto de entrada: ela carrega
    as fontes (YAML) e a inbox (txt) uma vez e expõe as linhas de "como cada
    fonte foi acessada".
    """

    caminho_fontes: Path | str | None = None
    caminho_inbox: Path | str | None = None
    fontes: FontesOferta = field(default_factory=FontesOferta)
    inbox: ResultadoInbox = field(default_factory=ResultadoInbox)
    carregado: bool = False

    def carregar(self) -> "EntradaOfertas":
        """Carrega fontes e inbox. Erros ficam como dado (``erros``)."""

        self.fontes = carregar_fontes_ofertas(self.caminho_fontes)
        self.inbox = ler_inbox_ofertas(self.caminho_inbox)
        self.carregado = True
        return self

    @property
    def erros(self) -> list[str]:
        return [*self.fontes.erros, *self.inbox.erros]

    def linhas_acesso(self, *, extra: list[str] | None = None) -> list[str]:
        return relatorio_fontes(self.fontes, self.inbox, extra=extra)

    def candidatas(self, *, maximo: int = 20) -> list[dict[str, str]]:
        return candidatas_do_inbox(self.inbox, maximo=maximo)

    def to_dict(self) -> dict[str, Any]:
        return {
            "carregado": self.carregado,
            "fontes": self.fontes.to_dict(),
            "inbox": self.inbox.to_dict(),
            "erros": self.erros,
        }


__all__ = [
    "ACESSO_AUTOMATICO",
    "ACESSO_MANUAL",
    "CAMINHO_FONTES_PADRAO",
    "CAMINHO_INBOX_PADRAO",
    "EntradaOfertas",
    "FonteOferta",
    "FontesOferta",
    "ResultadoInbox",
    "candidatas_do_inbox",
    "carregar_fontes_ofertas",
    "ler_inbox_ofertas",
    "relatorio_fontes",
    "urls_do_texto",
]
