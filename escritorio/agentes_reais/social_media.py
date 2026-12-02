"""Agente Social Media — gera roteiros, carrosséis e legendas localmente.

Fluxo (PASSO 4):

1. Entrada: tema (opcional), formato, eh_afiliado, palavra_cta, link.
2. Sem tema: pede 3 ganchos/temas e desenvolve o melhor.
3. Prompt versionado em ``escritorio.ia.prompts_social`` com a base do
   PASSO 1 injetada.
4. Gera pelo cliente Ollama existente, valida com o esquema (PASSO 2) e o
   linter (PASSO 3). Se houver bloqueio, regenera até 2 vezes passando os
   achados como correção; se persistir, salva como rascunho com os avisos.
5. Salva no SQLite e exporta em ``relatorios/social_media/`` (MD e JSON).
6. Avisos não vazios colocam "Revisar antes de publicar" no topo do relatório.
7. Aprovação humana muda o status para aprovado. Só item aprovado e sem
   bloqueio entra na fila de publicação/mensageiro.

Tudo local: o LLM nunca recebe credencial e nunca chama API de publicação.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from pydantic import ValidationError

from escritorio.dados.models import SocialMediaItem
from escritorio.dados.repository import Repository
from escritorio.ia.conhecimento import BaseConhecimento, carregar_base
from escritorio.ia.linter_social import NIVEL_AVISO, NIVEL_BLOQUEIA, Achado, LinterCompliance
from escritorio.ia.prompts_social import montar_prompt_social
from escritorio.ia.privacidade_texto import sanitizar_texto
from escritorio.ia.schemas_social import (
    FORMATO_CARROSSEL,
    FORMATO_LEGENDA,
    FORMATO_VIDEO,
    STATUS_APROVADO,
    STATUS_RASCUNHO,
    STATUS_REJEITADO,
    Carrossel,
    Legenda,
    VideoCurto,
)

logger = logging.getLogger(__name__)

FORMATO_CARROSSEL = FORMATO_CARROSSEL
FORMATO_LEGENDA = FORMATO_LEGENDA
FORMATO_VIDEO = FORMATO_VIDEO

TEMA_PADRAO = "Como conectar VSL e rastreamento da Fuzenix com a Eduzz (Órbita) para parar de perder vendas"

MAX_REGENERACOES = 2
AGENT_ID = "social"

FORMATOS_VALIDOS = (FORMATO_VIDEO, FORMATO_CARROSSEL, FORMATO_LEGENDA)

_ESQUEMAS: dict[str, dict[str, Any]] = {
    FORMATO_VIDEO: {
        "type": "object",
        "required": ["tema", "formato", "ganchos", "blocos", "cta", "hashtags", "duracao_s"],
        "properties": {
            "tema": {"type": "string"},
            "formato": {"type": "string", "enum": [FORMATO_VIDEO]},
            "ganchos": {"type": "array", "items": {"type": "string"}, "minItems": 3, "maxItems": 3},
            "blocos": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["tempo", "fala", "visual"],
                    "properties": {
                        "tempo": {"type": "string"},
                        "fala": {"type": "string"},
                        "visual": {"type": "string"},
                    },
                },
            },
            "cta": {"type": "string"},
            "hashtags": {"type": "array", "items": {"type": "string"}, "minItems": 3, "maxItems": 5},
            "duracao_s": {"type": "integer", "minimum": 30, "maximum": 60},
        },
    },
    FORMATO_CARROSSEL: {
        "type": "object",
        "required": ["tema", "formato", "slides", "hashtags"],
        "properties": {
            "tema": {"type": "string"},
            "formato": {"type": "string", "enum": [FORMATO_CARROSSEL]},
            "slides": {
                "type": "array",
                "minItems": 5,
                "maxItems": 8,
                "items": {
                    "type": "object",
                    "required": ["titulo", "corpo"],
                    "properties": {
                        "titulo": {"type": "string", "maxLength": 40},
                        "corpo": {"type": "string"},
                    },
                },
            },
            "hashtags": {"type": "array", "items": {"type": "string"}, "minItems": 3, "maxItems": 5},
        },
    },
    FORMATO_LEGENDA: {
        "type": "object",
        "required": ["tema", "formato", "headline", "corpo", "hashtags"],
        "properties": {
            "tema": {"type": "string"},
            "formato": {"type": "string", "enum": [FORMATO_LEGENDA]},
            "headline": {"type": "string"},
            "corpo": {"type": "string"},
            "hashtags": {"type": "array", "items": {"type": "string"}, "minItems": 3, "maxItems": 5},
        },
    },
}

_ESQUEMA_GANCHOS: dict[str, Any] = {
    "type": "object",
    "required": ["ganchos", "tema_escolhido"],
    "properties": {
        "ganchos": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 3,
            "maxItems": 3,
        },
        "tema_escolhido": {"type": "string"},
    },
}

_MODELOS: dict[str, Any] = {
    FORMATO_VIDEO: VideoCurto,
    FORMATO_CARROSSEL: Carrossel,
    FORMATO_LEGENDA: Legenda,
}


class ClienteIA(Protocol):
    """O que o agente precisa do cliente Ollama."""

    async def chat_json_livre(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        json_schema: dict[str, Any],
        max_attempts: int = 2,
    ) -> dict[str, Any]: ...


class ErroGeracaoSocialMedia(RuntimeError):
    """Falha ao gerar o conteúdo (esquema inválido, Ollama fora, etc.)."""


@dataclass(slots=True)
class ItemSocialMedia:
    """Conteúdo gerado, já validado pelo esquema e pelo linter."""

    id: str
    formato: str
    tema: str
    status: str
    eh_afiliado: bool
    palavra_cta: str
    link: str
    midia_path: str | None
    avisos: list[Achado] = field(default_factory=list)
    conteudo: dict[str, Any] = field(default_factory=dict)
    relatorio_md: str = ""
    relatorio_json: str = ""
    criado_em: str = ""

    @property
    def tem_bloqueio(self) -> bool:
        return any(achado.nivel == NIVEL_BLOQUEIA for achado in self.avisos)

    @property
    def tem_aviso(self) -> bool:
        return any(achado.nivel == NIVEL_AVISO for achado in self.avisos)

    @property
    def ganchos(self) -> list[str]:
        return list(self.conteudo.get("ganchos", []))

    @property
    def cta(self) -> str:
        return str(self.conteudo.get("cta", ""))

    @property
    def hashtags(self) -> list[str]:
        return list(self.conteudo.get("hashtags", []))

    @property
    def texto_publicavel(self) -> str:
        """Texto corrido do item, para quem só aceita texto.

        Inclui **tudo** que o público vê ou lê: o ``visual`` do vídeo (texto
        na tela), o ``fala``, os slides do carrossel, a legenda e as
        hashtags. O que não entra aqui não é publicado — e o que não é
        publicado não pode esconder promessa nem absoluto do linter.
        """
        if self.formato == FORMATO_LEGENDA:
            partes = [str(self.conteudo.get("headline", "")), str(self.conteudo.get("corpo", ""))]
        elif self.formato == FORMATO_CARROSSEL:
            partes = [
                f"{slide.get('titulo', '')}\n{slide.get('corpo', '')}"
                for slide in self.conteudo.get("slides", [])
            ]
        else:
            partes = [
                f"[{bloco.get('tempo', '')}] {bloco.get('fala', '')}\n"
                f"{bloco.get('visual', '')}"
                for bloco in self.conteudo.get("blocos", [])
            ]
            partes.append(self.cta)
        partes.extend(self.hashtags)
        return "\n\n".join(parte for parte in partes if parte)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "formato": self.formato,
            "tema": sanitizar_texto(self.tema),
            "status": self.status,
            "eh_afiliado": self.eh_afiliado,
            "palavra_cta": sanitizar_texto(self.palavra_cta),
            # O link vai para o relatório: a credencial sai, a URL fica.
            "link": sanitizar_texto(self.link),
            # O caminho da mídia é do dono: o relatório mostra só o nome
            # do arquivo, nunca a pasta.
            "midia_path": Path(self.midia_path).name if self.midia_path else None,
            "avisos": [
                {
                    "nivel": achado.nivel,
                    "regra": achado.regra,
                    "trecho": achado.trecho,
                    "mensagem": achado.mensagem,
                }
                for achado in self.avisos
            ],
            "conteudo": self.conteudo,
            "criado_em": self.criado_em,
        }


class SocialMediaService:
    """Serviço do agente Social Media."""

    def __init__(
        self,
        repository: Repository,
        client: ClienteIA,
        reports_dir: Path,
        model: str = "qwen3:4b-instruct",
        base: BaseConhecimento | None = None,
    ) -> None:
        self.repository = repository
        self.client = client
        self.reports_dir = Path(reports_dir)
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        self.model = model
        self.base = base if base is not None else carregar_base()
        self.linter = LinterCompliance.da_base(self.base)

    # ===== Geração =====

    async def gerar(
        self,
        *,
        formato: str = FORMATO_VIDEO,
        tema: str = "",
        eh_afiliado: bool = False,
        palavra_cta: str = "ORBITA",
        link: str = "link da bio",
        midia_path: str | None = None,
    ) -> ItemSocialMedia:
        """Gera o conteúdo, valida e salva. Devolve o item."""
        if formato not in FORMATOS_VALIDOS:
            raise ErroGeracaoSocialMedia(f"Formato desconhecido: {formato}")

        tema_final = tema.strip() or TEMA_PADRAO

        if tema.strip():
            item = await self._gerar_texto(
                formato=formato,
                tema=tema_final,
                eh_afiliado=eh_afiliado,
                palavra_cta=palavra_cta,
                link=link,
            )
        else:
            item = await self._gerar_com_ganchos(
                formato=formato,
                eh_afiliado=eh_afiliado,
                palavra_cta=palavra_cta,
                link=link,
            )

        item.midia_path = midia_path
        self._salvar(item)
        return item

    async def _gerar_com_ganchos(
        self,
        *,
        formato: str,
        eh_afiliado: bool,
        palavra_cta: str,
        link: str,
    ) -> ItemSocialMedia:
        """Sem tema: pede 3 ganchos/temas e desenvolve o melhor.

        São duas chamadas: a primeira propõe os 3 candidatos; a segunda
        desenvolve o melhor no formato pedido.
        """
        prompt = montar_prompt_social(
            base=self.base,
            tema="",
            formato=formato,
            palavra_cta=palavra_cta,
            link=link,
            eh_afiliado=eh_afiliado,
            apenas_ganchos=True,
        )

        try:
            proposta = await self.client.chat_json_livre(
                self.model,
                [{"role": "system", "content": prompt}],
                json_schema=_ESQUEMA_GANCHOS,
            )
        except Exception as exc:
            raise ErroGeracaoSocialMedia(f"Falha ao pedir os ganchos: {exc}") from exc

        ganchos = [str(gancho) for gancho in proposta.get("ganchos", []) if str(gancho).strip()]
        tema_escolhido = str(proposta.get("tema_escolhido", "")).strip() or TEMA_PADRAO

        if len(ganchos) < 3:
            raise ErroGeracaoSocialMedia("A IA não proposer 3 ganchos/temas.")

        return await self._gerar_texto(
            formato=formato,
            tema=tema_escolhido,
            eh_afiliado=eh_afiliado,
            palavra_cta=palavra_cta,
            link=link,
            ganchos_sugeridos=ganchos,
        )

    async def _gerar_texto(
        self,
        *,
        formato: str,
        tema: str,
        eh_afiliado: bool,
        palavra_cta: str,
        link: str,
        ganchos_sugeridos: list[str] | None = None,
    ) -> ItemSocialMedia:
        """Gera o texto final e valida esquema + linter, regenerando se bloquear."""
        payload_bruto: dict[str, Any] = {}
        achados: list[Achado] = []
        tentativas = 0

        while True:
            prompt = montar_prompt_social(
                base=self.base,
                tema=tema,
                formato=formato,
                palavra_cta=palavra_cta,
                link=link,
                eh_afiliado=eh_afiliado,
                achados=achados,
                ganchos_sugeridos=ganchos_sugeridos,
            )
            payload_bruto = await self._chamar(prompt, formato)

            item_validado = self._validar_esquema(formato, payload_bruto)
            achados = self.linter.lintar_item(item_validado)

            bloqueios = [achado for achado in achados if achado.nivel == NIVEL_BLOQUEIA]
            if not bloqueios:
                break

            if tentativas >= MAX_REGENERACOES:
                logger.warning(
                    "Social Media: %d bloqueio(s) persistiram após %d regenerações.",
                    len(bloqueios),
                    MAX_REGENERACOES,
                )
                break

            tentativas += 1
            logger.info("Social Media: regenerando (%d/%d) por %d bloqueio(s).",
                        tentativas, MAX_REGENERACOES, len(bloqueios))

        item = self._montar_item(
            formato=formato,
            payload=payload_bruto,
            achados=achados,
            eh_afiliado=eh_afiliado,
            palavra_cta=palavra_cta,
            link=link,
        )
        return item

    async def _chamar(self, prompt: str, formato: str) -> dict[str, Any]:
        """Chama o cliente Ollama com o JSON schema do formato."""
        mensagens = [{"role": "system", "content": prompt}]
        try:
            return await self.client.chat_json_livre(
                self.model,
                mensagens,
                json_schema=_ESQUEMAS[formato],
            )
        except ValidationError as exc:
            raise ErroGeracaoSocialMedia(f"Resposta inválida do Ollama: {exc}") from exc
        except Exception as exc:
            raise ErroGeracaoSocialMedia(f"Falha ao chamar o Ollama: {exc}") from exc

    def _validar_esquema(self, formato: str, payload: dict[str, Any]) -> Any:
        """Valida o payload contra o esquema do PASSO 2."""
        modelo = _MODELOS[formato]
        try:
            return modelo.model_validate(payload)
        except ValidationError as exc:
            raise ErroGeracaoSocialMedia(
                f"Resposta do Ollama não passou no esquema de {formato}: {exc}"
            ) from exc

    def _montar_item(
        self,
        *,
        formato: str,
        payload: dict[str, Any],
        achados: list[Achado],
        eh_afiliado: bool,
        palavra_cta: str,
        link: str,
    ) -> ItemSocialMedia:
        """Normaliza o payload e monta o item (sem salvar ainda)."""
        conteudo = dict(payload)
        conteudo.setdefault("formato", formato)
        conteudo["eh_afiliado"] = bool(eh_afiliado)
        conteudo["palavra_cta"] = palavra_cta
        conteudo["link"] = link

        item = ItemSocialMedia(
            id=f"sm-{uuid.uuid4().hex[:12]}",
            formato=formato,
            tema=str(conteudo.get("tema", "")),
            status=STATUS_RASCUNHO,
            eh_afiliado=bool(eh_afiliado),
            palavra_cta=palavra_cta,
            link=link,
            midia_path=None,
            avisos=list(achados),
            conteudo=conteudo,
            criado_em=datetime.now(timezone.utc).isoformat(),
        )
        return item

    # ===== Persistência e relatórios =====

    def _salvar(self, item: ItemSocialMedia) -> None:
        """Grava no SQLite e exporta os relatórios."""
        md, payload_json = self._relatorio(item)
        item.relatorio_md = md
        item.relatorio_json = payload_json

        # O id vai para o nome do arquivo: tem que ser seguro antes.
        id_seguro = _id_item_seguro(item.id)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        base = f"social-media-{formato_para_slug(item.formato)}-{stamp}-{id_seguro}"
        md_path = self.reports_dir / f"{base}.md"
        json_path = self.reports_dir / f"{base}.json"
        md_path.write_text(md, encoding="utf-8")
        json_path.write_text(payload_json, encoding="utf-8")

        self.repository.upsert_social_media_item(
            SocialMediaItem(
                id=item.id,
                formato=item.formato,
                tema=item.tema,
                status=item.status,
                eh_afiliado=item.eh_afiliado,
                palavra_cta=item.palavra_cta,
                link=item.link,
                midia_path=item.midia_path or "",
                avisos=json.dumps(
                    [
                        {
                            "nivel": achado.nivel,
                            "regra": achado.regra,
                            "trecho": achado.trecho,
                            "mensagem": achado.mensagem,
                        }
                        for achado in item.avisos
                    ],
                    ensure_ascii=False,
                ),
                conteudo=json.dumps(item.conteudo, ensure_ascii=False),
                relatorio_md=str(md_path),
                relatorio_json=str(json_path),
            )
        )

    def _relatorio(self, item: ItemSocialMedia) -> tuple[str, str]:
        """Monta o Markdown e o JSON do relatório."""
        linhas: list[str] = []

        if item.avisos:
            linhas.append("## Revisar antes de publicar")
            linhas.append("")
            for achado in item.avisos:
                linhas.append(f"- [{achado.nivel}] {achado.regra}: {achado.trecho} — {achado.mensagem}")
            linhas.append("")

        linhas.append("## Conteúdo")
        linhas.append("")
        linhas.append(f"- Formato: {item.formato}")
        linhas.append(f"- Tema: {sanitizar_texto(item.tema)}")
        linhas.append(f"- Status: {item.status}")
        linhas.append(f"- CTA: {sanitizar_texto(item.palavra_cta)}")
        linhas.append(f"- Link: {sanitizar_texto(item.link)}")
        linhas.append(f"- Afiliado: {'sim' if item.eh_afiliado else 'não'}")
        linhas.append("")

        conteudo = item.conteudo
        if item.formato == FORMATO_VIDEO:
            for indice, gancho in enumerate(conteudo.get("ganchos", []), start=1):
                linhas.append(f"### Gancho {indice}")
                linhas.append("")
                linhas.append(gancho)
                linhas.append("")
            for bloco in conteudo.get("blocos", []):
                linhas.append(f"**{bloco.get('tempo', '')}**")
                linhas.append("")
                linhas.append(f"- Fala: {bloco.get('fala', '')}")
                linhas.append(f"- Visual: {bloco.get('visual', '')}")
                linhas.append("")
            linhas.append(f"**CTA:** {conteudo.get('cta', '')}")
            linhas.append("")
            linhas.append(f"**Hashtags:** {' '.join(conteudo.get('hashtags', []))}")
            linhas.append("")
            linhas.append(f"**Duração:** {conteudo.get('duracao_s', '')}s")
            linhas.append("")
        elif item.formato == FORMATO_CARROSSEL:
            for indice, slide in enumerate(conteudo.get("slides", []), start=1):
                linhas.append(f"### Slide {indice} — {slide.get('titulo', '')}")
                linhas.append("")
                for linha in str(slide.get("corpo", "")).splitlines():
                    linhas.append(linha)
                linhas.append("")
            linhas.append(f"**Hashtags:** {' '.join(conteudo.get('hashtags', []))}")
            linhas.append("")
        else:
            linhas.append(f"### {conteudo.get('headline', '')}")
            linhas.append("")
            for paragrafo in str(conteudo.get("corpo", "")).split("\n\n"):
                linhas.append(paragrafo)
                linhas.append("")
            linhas.append(f"**Hashtags:** {' '.join(conteudo.get('hashtags', []))}")
            linhas.append("")

        linhas.append("---")
        linhas.append("Gerado localmente pelo agente Social Media. Nenhum dado saiu do computador.")
        linhas.append("")

        md = "\n".join(linhas)
        payload_json = json.dumps(item.to_dict(), ensure_ascii=False, indent=2)
        return md, payload_json

    # ===== Consulta e aprovação =====

    def obter(self, item_id: str) -> ItemSocialMedia | None:
        """Lê um item do SQLite."""
        registro = self.repository.get_social_media_item(item_id)
        if registro is None:
            return None
        return self._do_registro(registro)

    def listar(self, status: str | None = None, formato: str | None = None) -> list[ItemSocialMedia]:
        return [
            self._do_registro(registro)
            for registro in self.repository.list_social_media_items(status=status, formato=formato)
        ]

    def _do_registro(self, registro: SocialMediaItem) -> ItemSocialMedia:
        conteudo = json.loads(registro.conteudo or "{}")
        avisos_raw = json.loads(registro.avisos or "[]")
        avisos = [
            Achado(
                nivel=str(achado.get("nivel", NIVEL_AVISO)),
                regra=str(achado.get("regra", "")),
                trecho=str(achado.get("trecho", "")),
                mensagem=str(achado.get("mensagem", "")),
            )
            for achado in avisos_raw
            if isinstance(achado, dict)
        ]
        return ItemSocialMedia(
            id=registro.id,
            formato=registro.formato,
            tema=registro.tema,
            status=registro.status,
            eh_afiliado=registro.eh_afiliado,
            palavra_cta=registro.palavra_cta,
            link=registro.link,
            midia_path=registro.midia_path or None,
            avisos=avisos,
            conteudo=conteudo,
            relatorio_md=registro.relatorio_md,
            relatorio_json=registro.relatorio_json,
            criado_em=registro.criado_em.isoformat() if registro.criado_em else "",
        )

    def aprovar(self, item_id: str) -> ItemSocialMedia | None:
        """Aprovação humana: muda o status para aprovado."""
        registro = self.repository.get_social_media_item(item_id)
        if registro is None:
            return None
        registro.status = STATUS_APROVADO
        self.repository.upsert_social_media_item(registro)
        return self.obter(item_id)

    def rejeitar(self, item_id: str) -> ItemSocialMedia | None:
        registro = self.repository.get_social_media_item(item_id)
        if registro is None:
            return None
        registro.status = STATUS_REJEITADO
        self.repository.upsert_social_media_item(registro)
        return self.obter(item_id)

    def pode_entrar_na_fila(self, item_id: str) -> bool:
        """Só item aprovado e sem bloqueio entra na fila de publicação/mensageiro."""
        item = self.obter(item_id)
        if item is None:
            return False
        return item.status == STATUS_APROVADO and not item.tem_bloqueio

    def status(self) -> dict[str, Any]:
        """Resumo local do agente."""
        itens = self.listar()
        return {
            "total": len(itens),
            "rascunhos": sum(1 for item in itens if item.status == STATUS_RASCUNHO),
            "aprovados": sum(1 for item in itens if item.status == STATUS_APROVADO),
            "rejeitados": sum(1 for item in itens if item.status == STATUS_REJEITADO),
            "com_bloqueio": sum(1 for item in itens if item.tem_bloqueio),
            "com_aviso": sum(1 for item in itens if item.tem_aviso),
            "relatorios_dir": str(self.reports_dir),
        }


def formato_para_slug(formato: str) -> str:
    return {
        FORMATO_VIDEO: "video",
        FORMATO_CARROSSEL: "carrossel",
        FORMATO_LEGENDA: "legenda",
    }.get(formato, "item")


# Id de item seguro para nome de arquivo: letra, número, hífen e
# sublinhado. Nada de barra, ponto ou dois-pontos — sem travessia de
# caminho e sem colisão no Windows.
_ID_ITEM_VALIDO = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _id_item_seguro(item_id: str) -> str:
    """Valida o id do item antes dele virar nome de arquivo.

    O id nasce no servidor (``sm-<uuid>``), mas volta do SQLite e pode ser
    reescrito por quem chama o serviço. Um id com ``..`` ou ``/`` escreveria
    fora da pasta de relatórios.
    """
    if not _ID_ITEM_VALIDO.match(item_id):
        raise ValueError(
            f"id de item inválido para nome de arquivo: {item_id!r}. "
            "Use apenas letras, números, hífen e sublinhado (até 64 caracteres)."
        )
    return item_id


async def _main(argv: list[str] | None = None) -> int:
    """Comando de exemplo: gera um roteiro de vídeo e salva em relatorios/social_media/.

    Usa o Ollama local. Não envia nada para fora do computador.
    """
    import argparse

    from escritorio.config.settings import get_settings
    from escritorio.dados.database import create_database
    from escritorio.dados.repository import Repository
    from escritorio.ia.client import OllamaClient

    parser = argparse.ArgumentParser(description="Agente Social Media (Fuzenix + Órbita)")
    parser.add_argument("--formato", default=FORMATO_VIDEO, choices=list(FORMATOS_VALIDOS))
    parser.add_argument("--tema", default="")
    parser.add_argument("--modelo", default="qwen3:4b-instruct")
    parser.add_argument("--afiliado", action="store_true")
    args = parser.parse_args(argv)

    settings = get_settings()
    engine = create_database(settings.db_path)
    try:
        servico = SocialMediaService(
            repository=Repository(engine),
            client=OllamaClient(settings.ollama_url, settings.ollama_timeout_seconds),
            reports_dir=settings.reports_dir / "social_media",
            model=args.modelo,
        )
        item = await servico.gerar(
            formato=args.formato,
            tema=args.tema,
            eh_afiliado=args.afiliado,
        )
        print(f"Item {item.id} — {item.formato} — status {item.status}")
        print(f"Relatório: {item.relatorio_md}")
        if item.avisos:
            print(f"Avisos ({len(item.avisos)}):")
            for achado in item.avisos:
                print(f"  [{achado.nivel}] {achado.regra}: {achado.trecho}")
        return 0
    finally:
        engine.dispose()


def main(argv: list[str] | None = None) -> int:
    """Ponto de entrada do comando de exemplo."""
    import asyncio

    return asyncio.run(_main(argv))


if __name__ == "__main__":
    raise SystemExit(main())
