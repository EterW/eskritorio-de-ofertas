"""Conectores de publicação (PASSO 5).

Uma rede = um arquivo. A interface é a mesma para todas:

- ``validar_conta(conta)`` → confere se a conta do dono está pronta.
- ``publicar(item, midia_path)`` → publica e devolve o resultado.
- ``agendar(item, quando)`` → registra a publicação para o horário.

Dois conectores nesta etapa:

- ``ConectorFalso``: usado nos testes. Não tem rede nenhuma.
- ``ConectorInstagram``: esqueleto da API oficial do Instagram (Graph API).
  Fica escrito conforme a documentação oficial, mas **não faz chamada de
  rede**: o transporte HTTP entra em uma etapa posterior, com o dono
  configuredo e com a conta real.

Requisitos da API oficial do Instagram (documentação lida em 2026-11-30,
developers.facebook.com/docs/instagram-platform/content-publishing):

- Conta profissional do Instagram (pessoal não publica por esta API).
- Permissão ``instagram_content_publish``. Com Facebook Login o app precisa
  de Standard Access (limite de contas) ou Advanced Access (auditoria da Meta
  para produção).
- Token do usuário: ``instagram_basic`` + ``instagram_content_publish``
  (Facebook Login), ou ``instagram_business_basic`` +
  ``instagram_business_content_publish`` (Instagram Login).
- A mídia precisa estar em **servidor público**: o Meta faz cURL na URL no
  momento da publicação. Um caminho local não serve.
- Publicação em duas etapas: cria o container (``/<IG_ID>/media``) e publica
  (``/<IG_ID>/media_publish``). O container só pode ser publicado 24 h depois
  de criado.
- Limite: 100 posts API-published em 24 h móveis; carrossel conta como 1 post
  (a doc cita 50 para contas com carrossel em uma seção — a referência
  ``GET /<IG_ID>/content_publishing_limit`` é a fonte da verdade por conta).
- O post sai público no momento da publicação, sem fase de auditoria
  privada. "Trial reels" existem só para Reels.
- Poll de ``GET /<IG_CONTAINER_ID>?fields=status_code``: ``IN_PROGRESS``,
  ``FINISHED``, ``PUBLISHED``, ``EXPIRED`` (24 h) ou ``ERROR``.
- ``is_ai_generated=true`` declara uso de IA no container.

Nada aqui importa ``httpx`` nem faz requisição: o esqueleto do Instagram é
de propósito, sem rede até a etapa seguinte.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from typing import Any, Protocol

from ..ia.schemas_social import FORMATO_CARROSSEL, FORMATO_VIDEO

logger = logging.getLogger(__name__)

REDE_INSTAGRAM = "instagram"
REDE_TIKTOK = "tiktok"
REDE_YOUTUBE = "youtube"

# Formatos que exigem arquivo de mídia na publicação.
FORMATOS_COM_MIDIA: tuple[str, ...] = (FORMATO_VIDEO, FORMATO_CARROSSEL)

# Versão da Graph API lida na documentação oficial (conferida em 2026-11-30).
META_GRAPH_VERSION_PADRAO = "v27.0"

# Limite oficial: 100 posts em 24 h móveis por conta.
LIMITE_DIARIO_INSTAGRAM = 100


@dataclass(slots=True)
class ResultadoPublicacao:
    """Desfecho de uma tentativa de publicação."""

    ok: bool
    id_publicacao: str = ""
    id_post: str = ""
    erro: str = ""
    detalhe: str = ""
    dry_run: bool = False
    tentativas: int = 0
    extras: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "id_publicacao": self.id_publicacao,
            "id_post": self.id_post,
            "erro": self.erro,
            "detalhe": self.detalhe,
            "dry_run": self.dry_run,
            "tentativas": self.tentativas,
            "extras": dict(self.extras),
        }


@dataclass(slots=True)
class ResultadoValidacao:
    """Resultado da checagem de conta."""

    ok: bool
    detalhe: str = ""
    id_conta: str = ""
    exige_revisao: bool = False
    erros: list[str] = field(default_factory=list)


class ConectorRede(Protocol):
    """A interface que toda rede precisa cumprir."""

    rede: str

    def validar_conta(self, conta: str) -> ResultadoValidacao: ...

    def publicar(self, item: Any, midia_path: str | None = None) -> ResultadoPublicacao: ...

    def agendar(self, item: Any, quando: Any) -> ResultadoPublicacao: ...


def _texto_do_item(item: Any) -> str:
    """Texto publicável do item (mesma ordem do relatório do PASSO 4)."""
    getter = getattr(item, "texto_publicavel", None)
    if callable(getter):
        return str(getter())
    if isinstance(item, dict):
        partes: list[str] = []
        for chave in ("headline", "corpo", "cta", "tema"):
            valor = item.get(chave)
            if isinstance(valor, str):
                partes.append(valor)
        for chave in ("ganchos", "hashtags"):
            valores = item.get(chave)
            if isinstance(valores, list):
                partes.extend(str(valor) for valor in valores)
        return "\n\n".join(parte for parte in partes if parte)
    return str(item)


def _id_publicacao_estavel(item: Any, conta: str, rede: str) -> str:
    """Idempotência: mesmo item + mesma conta + mesma rede = mesmo id.

    Derivado do id do item, não do conteúdo: se o dono edita o texto, o id
    continua o mesmo e o item não é publicado duas vezes.
    """
    id_item = str(getattr(item, "id", "") or "")
    if not id_item and isinstance(item, dict):
        id_item = str(item.get("id", "") or "")
    semente = f"{rede}|{conta}|{id_item}"
    return "pub-" + hashlib.sha256(semente.encode("utf-8")).hexdigest()[:24]


class ConectorFalso:
    """Conector de mentira: registra o que faria, sem rede nenhuma.

    Usado nos testes e no ``dry_run`` manual. Também serve de referência
    para o formato do resultado que os conectores reais precisam devolver.
    """

    def __init__(
        self,
        rede: str = REDE_INSTAGRAM,
        *,
        falhar: bool = False,
        mensagem: str = "falha simulada",
        conta_valida: bool = True,
        id_post_prefixo: str = "fake-post",
    ) -> None:
        self.rede = rede
        self.falhar = falhar
        self.mensagem = mensagem
        self.conta_valida = conta_valida
        self.id_post_prefixo = id_post_prefixo
        self.chamadas = 0
        self.ultimo_item: Any = None
        self.ultima_midia: str | None = None
        self.agendamentos: list[tuple[Any, Any]] = []

    def validar_conta(self, conta: str) -> ResultadoValidacao:
        if not self.conta_valida:
            return ResultadoValidacao(
                ok=False,
                detalhe="conta não validada (simulado)",
                id_conta=conta,
                erros=["conta inválida (simulado)"],
            )
        return ResultadoValidacao(
            ok=True,
            detalhe="conta ok (simulado)",
            id_conta=conta,
        )

    def publicar(self, item: Any, midia_path: str | None = None) -> ResultadoPublicacao:
        self.chamadas += 1
        self.ultimo_item = item
        self.ultima_midia = midia_path
        id_publicacao = _id_publicacao_estavel(item, getattr(self, "conta_atual", ""), self.rede)
        if self.falhar:
            return ResultadoPublicacao(
                ok=False,
                id_publicacao=id_publicacao,
                erro=self.mensagem,
                tentativas=1,
            )
        return ResultadoPublicacao(
            ok=True,
            id_publicacao=id_publicacao,
            id_post=f"{self.id_post_prefixo}-{self.chamadas}",
            detalhe="publicação simulada",
            tentativas=1,
        )

    def agendar(self, item: Any, quando: Any) -> ResultadoPublicacao:
        self.agendamentos.append((item, quando))
        return ResultadoPublicacao(
            ok=True,
            id_publicacao=_id_publicacao_estavel(item, getattr(self, "conta_atual", ""), self.rede),
            detalhe=f"agendado para {quando} (simulado)",
        )


class ConectorInstagram:
    """Esqueleto da API oficial do Instagram (Graph API).

    Escrito conforme a documentação oficial, **sem chamada de rede**. Este
    passo entrega a interface, a validação de conta e a montagem do payload
    de criação de container; o transporte HTTP fica para a etapa seguinte,
    com credencial real e conta configurada pelo dono.

    Requisitos registrados (documentação lida em 2026-11-30):

    - Conta profissional do Instagram.
    - Permissão ``instagram_content_publish``.
    - Mídia em URL pública (o Meta faz cURL). Caminho local não serve.
    - Duas etapas: container e ``media_publish``.
    - Limite de 100 posts em 24 h por conta.
    """

    def __init__(
        self,
        token: str = "",
        ig_id: str = "",
        *,
        api_version: str = META_GRAPH_VERSION_PADRAO,
        host: str = "https://graph.facebook.com",
    ) -> None:
        self.token = token
        self.ig_id = ig_id.strip()
        self.api_version = api_version
        self.host = host.rstrip("/")
        self.conta_atual = ""

    @property
    def configured(self) -> bool:
        return bool(self.token.strip() and self.ig_id)

    def validar_conta(self, conta: str) -> ResultadoValidacao:
        """Confere o que a API oficial exige — sem sair do PC."""
        if not self.token.strip():
            return ResultadoValidacao(
                ok=False,
                detalhe="token do Instagram ausente",
                id_conta=conta,
                erros=["token ausente (META_ACCESS_TOKEN / instagram_token)"],
            )
        if not self.ig_id:
            return ResultadoValidacao(
                ok=False,
                detalhe="ig_user_id da conta profissional ausente",
                id_conta=conta,
                erros=["id público da conta ausente (id_publico no publicacao.yaml)"],
            )
        return ResultadoValidacao(
            ok=True,
            detalhe=(
                "token e id presentes; falta a verificação online da conta "
                "(GET /me?fields=ig_business_account)"
            ),
            id_conta=self.ig_id,
            exige_revisao=True,
        )

    def _payload_container(self, item: Any, midia_url: str, *, carousel: bool = False) -> dict[str, Any]:
        """Monta o corpo do POST /<IG_ID>/media conforme a documentação."""
        payload: dict[str, Any] = {"caption": _texto_do_item(item)[:2200]}
        if carousel:
            payload["media_type"] = "CAROUSEL"
            payload["children"] = midia_url
        else:
            payload["media_type"] = "REELS" if item.formato == FORMATO_VIDEO else "IMAGE"
            payload["image_url" if item.formato != FORMATO_VIDEO else "video_url"] = midia_url
        payload["is_ai_generated"] = True
        return payload

    def publicar(self, item: Any, midia_path: str | None = None) -> ResultadoPublicacao:
        """Esqueleto: monta o que seria enviado e explica por que não envia."""
        id_publicacao = _id_publicacao_estavel(item, self.conta_atual, REDE_INSTAGRAM)
        formato = str(getattr(item, "formato", ""))
        if formato in FORMATOS_COM_MIDIA and not midia_path:
            return ResultadoPublicacao(
                ok=False,
                id_publicacao=id_publicacao,
                erro=f"mídia ausente: {formato} exige arquivo publicado em URL pública",
                tentativas=1,
            )
        return ResultadoPublicacao(
            ok=False,
            id_publicacao=id_publicacao,
            erro=(
                "conector do Instagram em esqueleto: a chamada de rede entra na etapa "
                "seguinte, com conta e token do dono configurados"
            ),
            tentativas=0,
        )

    def agendar(self, item: Any, quando: Any) -> ResultadoPublicacao:
        """Esqueleto: a API oficial não agenda — quem agenda é o agente."""
        return ResultadoPublicacao(
            ok=False,
            id_publicacao=_id_publicacao_estavel(item, self.conta_atual, REDE_INSTAGRAM),
            erro="agendamento é feito pelo agente (fila local), não pela API do Instagram",
            tentativas=0,
        )

    def registrar_credenciais(self, token: str, ig_id: str) -> None:
        """Guarda a credencial em memória. Nunca é serializada nem logada."""
        self.token = token
        self.ig_id = ig_id.strip()
