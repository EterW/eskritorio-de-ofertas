"""Material ORIGINAL do agente NSI: roteiro, legenda e gancho próprios.

Duas regras da especificação (docs/agente_nsi_ofertas.md, regra 5):

1. O material é **original**: mesmo gancho, ângulo e estrutura da oferta
   analisada, reescritos com as palavras do agente. Nada de texto, imagem,
   vídeo, voz, depoimento ou marca de terceiro entra no prompt — só fatos da
   própria oferta e a estrutura definida pelo ESTRATEGISTA.
2. A geração só acontece **quando o botão é confirmado**. Com
   ``perguntar_antes_de_gerar`` ligado (padrão), o agente pergunta antes;
   com ele desligado, gera direto. A decisão é do dono e fica registrada.

O material sai como rascunho para revisão humana. Ele nunca entra no funil de
publicação sozinho.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from ..ia.nsi_schema import FichaOferta
from ..ia.prompts_nsi import ESQUEMA_MATERIAL, montar_prompt_material
from .nsi_numeros import numeros_do_contexto, sem_numeros_inventados

logger = logging.getLogger(__name__)

FORMATO_VIDEO = "video"
FORMATO_LEGENDA = "legenda"
FORMATO_CARROSSEL = "carrossel"
FORMATOS_VALIDOS = (FORMATO_VIDEO, FORMATO_LEGENDA, FORMATO_CARROSSEL)

# Palavras proibidas: promessa de resultado garantido.
PROMESSAS_PROIBIDAS = (
    "garantido",
    "garantida",
    "fique rico",
    "dinheiro garantido",
    "sem risco",
    "prometo",
    "resultado certo",
    "100%",
    "lucro garantido",
    "ganhe dinheiro",
)

# Absolutos que soam como promessa universal.
ABSOLUTOS_PROIBIDOS = ("nunca", "sempre", "sem nenhum", "zero chance", "acertamos sempre")


@dataclass(slots=True)
class MaterialOriginal:
    """O material gerado, pronto para revisão humana."""

    formato: str
    gancho: str = ""
    roteiro: list[str] = field(default_factory=list)
    cta: str = ""
    legenda: str = ""
    hashtags: list[str] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)
    fonte_estrutura: str = "estrategista"
    llm_aplicado: bool = False

    @property
    def ok(self) -> bool:
        return bool(self.gancho) and bool(self.roteiro)

    def to_dict(self) -> dict[str, Any]:
        return {
            "formato": self.formato,
            "gancho": self.gancho,
            "roteiro": list(self.roteiro),
            "cta": self.cta,
            "legenda": self.legenda,
            "hashtags": list(self.hashtags),
            "avisos": list(self.avisos),
            "fonte_estrutura": self.fonte_estrutura,
            "llm_aplicado": self.llm_aplicado,
        }

    def para_relatorio(self) -> list[str]:
        """O material em linhas, para a seção 8 do relatório."""

        linhas = [f"Formato: {self.formato}", "", f"Gancho: {self.gancho}", ""]
        if self.roteiro:
            linhas.append("Roteiro:")
            linhas.extend(f"- {bloco}" for bloco in self.roteiro)
            linhas.append("")
        if self.cta:
            linhas.append(f"CTA: {self.cta}")
        if self.legenda:
            linhas.append("")
            linhas.append(f"Legenda: {self.legenda}")
        if self.hashtags:
            linhas.append("")
            linhas.append("Hashtags: " + " ".join(self.hashtags))
        if self.avisos:
            linhas.append("")
            linhas.append("Avisos (revisar antes de publicar):")
            linhas.extend(f"- {aviso}" for aviso in self.avisos)
        return linhas


@dataclass(slots=True)
class DecisaoGeracao:
    """A decisão de gerar ou não: o botão é a chave."""

    gerar: bool
    motivo: str
    perguntou: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "gerar": self.gerar,
            "motivo": self.motivo,
            "perguntou": self.perguntou,
        }


class GeradorMaterial:
    """Gera o material original a partir da oferta e do plano do ESTRATEGISTA."""

    def __init__(self, client: Any | None = None, model: str = "qwen3:4b-instruct") -> None:
        self.client = client
        self.model = model

    # ------------------------------------------------------------- decisão

    def decidir(
        self,
        *,
        confirmado: bool | None,
        perguntar_antes_de_gerar: bool = True,
    ) -> DecisaoGeracao:
        """Decide se o material é gerado.

        ``confirmado`` é o estado do botão:

        - ``True`` — o dono confirmou: gera.
        - ``False`` — o dono negou: não gera.
        - ``None`` — o botão não foi acionado: não gera.

        Com ``perguntar_antes_de_gerar`` ligado, a ausência de confirmação vira
        pergunta explícita no relatório. Desligado, o padrão é gerar só quando
        o botão foi confirmado — a confirmação continua obrigatória.
        """

        if confirmado is True:
            return DecisaoGeracao(gerar=True, motivo="botão de gerar confirmado pelo dono")
        if confirmado is False:
            return DecisaoGeracao(gerar=False, motivo="dono não quer gerar material")
        if perguntar_antes_de_gerar:
            return DecisaoGeracao(
                gerar=False,
                motivo="material não gerado: o dono precisa confirmar o botão de gerar",
                perguntou=True,
            )
        return DecisaoGeracao(
            gerar=False,
            motivo="material não gerado: o botão de gerar não foi acionado",
        )

    # ------------------------------------------------------------- linter

    def _linhar(self, material: MaterialOriginal, *, palavra_cta: str) -> None:
        """Aplica o linter de compliance: promessa e absoluto são bloqueios."""

        texto = " ".join(
            [material.gancho, *material.roteiro, material.cta, material.legenda]
        ).lower()

        for palavra in PROMESSAS_PROIBIDAS:
            if palavra in texto:
                material.avisos.append(
                    f"Promessa proibida no material: {palavra!r}. "
                    "Reescreva sem garantia de resultado."
                )
        for palavra in ABSOLUTOS_PROIBIDOS:
            if palavra in texto:
                material.avisos.append(
                    f"Absoluto no material: {palavra!r}. Prefira 'ajuda a', 'permite', 'pode'."
                )
        if palavra_cta and palavra_cta.lower() not in material.cta.lower():
            material.avisos.append(
                f"A palavra-chave do CTA ({palavra_cta!r}) não aparece no CTA gerado."
            )
        if not material.gancho:
            material.avisos.append("Gancho vazio: o material precisa de uma primeira linha.")
        if len(material.gancho) > 120:
            material.avisos.append(
                f"Gancho com {len(material.gancho)} caracteres: corte para até 120."
            )

    # ------------------------------------------------------------- geração

    async def gerar(
        self,
        ficha: FichaOferta,
        *,
        angulo: str = "",
        estrutura: list[str] | None = None,
        formato: str = FORMATO_VIDEO,
        palavra_cta: str = "EU QUERO",
        observacoes: str = "",
    ) -> MaterialOriginal:
        """Gera o material original. Sem Ollama, devolve um aviso explícito."""

        formato = formato if formato in FORMATOS_VALIDOS else FORMATO_VIDEO
        material = MaterialOriginal(formato=formato)

        if self.client is None:
            material.avisos.append(
                "Material não gerado: cliente Ollama não configurado nesta execução. "
                "O esqueleto do plano continua no relatório."
            )
            return material

        prompt = montar_prompt_material(
            url=ficha.url,
            nome_oferta=ficha.nome.valor,
            preco=ficha.preco.formatado(prefixo="R$ "),
            comissao=ficha.comissao.formatado(prefixo="R$ "),
            garantia=ficha.garantia.formatado(),
            urgencia=ficha.urgencia.formatado(),
            prova_social=ficha.prova_social.formatado(),
            ângulo=angulo,
            estrutura=list(estrutura or []),
            formato=formato,
            palavra_cta=palavra_cta,
            observacoes=observacoes,
        )

        try:
            payload = await self.client.chat_json_livre(
                self.model,
                [{"role": "system", "content": prompt}],
                json_schema=ESQUEMA_MATERIAL,
            )
        except Exception as exc:
            logger.warning("MATERIAL: Ollama indisponível (%s).", exc)
            material.avisos.append(
                f"Material não gerado: o LLM local não respondeu ({exc})."
            )
            return material

        # Números permitidos: só os que o contexto que foi dado ao LLM tem.
        permitidos = numeros_do_contexto(
            ficha.preco.formatado(),
            ficha.preco_original.formatado(),
            ficha.comissao.formatado(),
            angulo,
            *estrutura,
        )

        material.gancho = sem_numeros_inventados(
            str(payload.get("gancho", "") or "").strip(), permitidos
        )
        material.roteiro = [
            sem_numeros_inventados(str(item).strip(), permitidos)
            for item in payload.get("roteiro", [])
            if str(item).strip()
        ]
        material.cta = sem_numeros_inventados(
            str(payload.get("cta", "") or "").strip(), permitidos
        )
        material.legenda = sem_numeros_inventados(
            str(payload.get("legenda", "") or "").strip(), permitidos
        )
        material.hashtags = [
            str(item).strip() for item in payload.get("hashtags", []) if str(item).strip()
        ]
        material.llm_aplicado = True
        self._linhar(material, palavra_cta=palavra_cta)
        return material


__all__ = [
    "ABSOLUTOS_PROIBIDOS",
    "DecisaoGeracao",
    "FORMATO_CARROSSEL",
    "FORMATO_LEGENDA",
    "FORMATO_VIDEO",
    "FORMATOS_VALIDOS",
    "GeradorMaterial",
    "MaterialOriginal",
    "PROMESSAS_PROIBIDAS",
]
