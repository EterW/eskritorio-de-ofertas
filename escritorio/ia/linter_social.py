"""Linter de compliance do agente Social Media (PASSO 3).

Determinístico: sem LLM, sem rede, sem Ollama. Recebe o texto e devolve
achados com ``nivel`` (bloqueia | aviso), ``regra`` e ``trecho``.

O resultado do linter é a única validação que vale. Nunca confie no
checklist que o LLM escreve sobre si mesmo.

Comparação por fronteira de palavra, tolerante a acentos e maiúsculas.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Iterable

from escritorio.ia.conhecimento import STATUS_CONFIRMADO

NIVEL_BLOQUEIA = "bloqueia"
NIVEL_AVISO = "aviso"

REGRA_PROMESSA = "promessa"
REGRA_ABSOLUTO = "absoluto"
REGRA_HASHTAGS = "hashtags_fora_do_limite"
REGRA_SLIDE_TITULO = "slide_titulo_longo"
REGRA_SLIDE_CORPO = "slide_corpo_longo"
REGRA_AFILIADO = "afiliado_sem_divulgacao"
REGRA_TERMO_FORA = "termo_fora_da_base"
REGRA_INTEGRACAO = "integracao_nao_confirmada"
REGRA_VISUAL_RESULTADO = "visual_sugere_resultado"
REGRA_CAUSALIDADE = "causalidade_sem_possibilidade"

HASHTAGS_MIN = 3
HASHTAGS_MAX = 5
TITULO_MAX_CARACTERES = 40
CORPO_MAX_LINHAS = 3


@dataclass(frozen=True, slots=True)
class Achado:
    """Um problema encontrado no texto."""

    nivel: str
    regra: str
    trecho: str
    mensagem: str

    def __str__(self) -> str:
        return f"[{self.nivel}] {self.regra}: {self.trecho}"


# ===== Normalização =====


def _normalizar(texto: str) -> str:
    """Minúsculas, sem acento, espaços colapsados."""
    decomposto = unicodedata.normalize("NFKD", texto.casefold())
    sem_acento = "".join(c for c in decomposto if not unicodedata.combining(c))
    return " ".join(sem_acento.split())


def _limiar(texto: str) -> str:
    """Normaliza e troca separadores por espaço, preservando a pontuação real.

    Usado na busca por frase: "event_id" vira "event id" e "24/7" vira "24 7",
    assim a fronteira de palavra funciona igual em qualquer forma.
    """
    normalizado = _normalizar(texto)
    return re.sub(r"[^\w\s%]+", " ", normalizado, flags=re.UNICODE)


# ===== Regras: promessas e absolutos =====

_PROMESSAS = (
    "prometo",
    "promessa",
    "garantido",
    "garantida",
    "garanto",
    "fique rico",
    "ficar rico",
    "sem risco",
    "resultado garantido",
    "ganho garantido",
)

_ABSOLUTOS = (
    "zero",
    "nunca",
    "100%",
    "sem perda",
    "sem erro",
    "sempre",
    "impossivel falhar",
)

# "resultado em X dias": X numérico (um ou dois dígitos).
_PRAZO = re.compile(r"\bresultado\s+em\s+\d{1,2}\s+dias\b")


def _busca_frase(texto_normalizado: str, expressao: str) -> str | None:
    """Acha a expressão por fronteira de palavra. Devolve o trecho original (lower).

    A comparação é feita sobre a sequência de tokens alfanuméricos do texto:
    "zero" casa em "Zero recuperação" mas não em "Zeroizei" nem em "zerocópia".
    Tokens da expressão precisam aparecer consecutiveamente.
    """
    alvo = _tokens(expressao)
    if not alvo:
        return None

    sequencia = _tokens(texto_normalizado)
    if not sequencia:
        return None

    largura = len(alvo)
    for inicio in range(len(sequencia) - largura + 1):
        if sequencia[inicio : inicio + largura] == alvo:
            return expressao

    return None


def _tokens(texto: str) -> list[str]:
    """Quebra o texto em tokens alfanuméricos normalizados."""
    normalizado = _limiar(texto)
    return [token for token in re.findall(r"\w+", normalizado, flags=re.UNICODE) if token]


def _regra_promessa(texto: str) -> list[Achado]:
    normalizado = _limiar(texto)
    achados: list[Achado] = []

    for expressao in _PROMESSAS:
        if _busca_frase(normalizado, expressao):
            achados.append(
                Achado(
                    nivel=NIVEL_BLOQUEIA,
                    regra=REGRA_PROMESSA,
                    trecho=expressao,
                    mensagem=f"Promessa de resultado não permitida: {expressao!r}.",
                )
            )

    prazo = _PRAZO.search(normalizado)
    if prazo:
        achados.append(
            Achado(
                nivel=NIVEL_BLOQUEIA,
                regra=REGRA_PROMESSA,
                trecho=prazo.group(0),
                mensagem="Promessa de prazo não permitida.",
            )
        )

    return achados


def _regra_absoluto(texto: str) -> list[Achado]:
    normalizado = _limiar(texto)
    achados: list[Achado] = []

    for expressao in _ABSOLUTOS:
        if _busca_frase(normalizado, expressao):
            achados.append(
                Achado(
                    nivel=NIVEL_BLOQUEIA,
                    regra=REGRA_ABSOLUTO,
                    trecho=expressao,
                    mensagem=f"Absoluto não permitido: {expressao!r}.",
                )
            )

    return achados


# ===== Hashtags =====

# Hashtag de verdade: começa em fronteira de palavra. "R#10" e "US#100"
# são referência de modelo (o "#" colado numa palavra), não hashtag.
_HASHTAG = re.compile(r"(?<![^\W\d_])#\w+", re.UNICODE)


def _regra_hashtags(texto: str) -> list[Achado]:
    hashtags = _HASHTAG.findall(texto)
    if not hashtags:
        return []
    if HASHTAGS_MIN <= len(hashtags) <= HASHTAGS_MAX:
        return []
    return [
        Achado(
            nivel=NIVEL_BLOQUEIA,
            regra=REGRA_HASHTAGS,
            trecho=" ".join(hashtags),
            mensagem=f"{len(hashtags)} hashtags; o limite é {HASHTAGS_MIN} a {HASHTAGS_MAX}.",
        )
    ]


# ===== Slides (carrossel) =====


def _regra_slides(slides: Iterable[Any]) -> list[Achado]:
    achados: list[Achado] = []
    for indice, slide in enumerate(slides):
        titulo = getattr(slide, "titulo", "") or ""
        corpo = getattr(slide, "corpo", "") or ""
        if len(titulo) > TITULO_MAX_CARACTERES:
            achados.append(
                Achado(
                    nivel=NIVEL_BLOQUEIA,
                    regra=REGRA_SLIDE_TITULO,
                    trecho=titulo,
                    mensagem=f"Slide {indice + 1}: título com {len(titulo)} caracteres; máximo é {TITULO_MAX_CARACTERES}.",
                )
            )
        linhas = [linha for linha in corpo.splitlines() if linha.strip()]
        if len(linhas) > CORPO_MAX_LINHAS:
            achados.append(
                Achado(
                    nivel=NIVEL_BLOQUEIA,
                    regra=REGRA_SLIDE_CORPO,
                    trecho=corpo,
                    mensagem=f"Slide {indice + 1}: corpo com {len(linhas)} linhas; máximo é {CORPO_MAX_LINHAS}.",
                )
            )
    return achados


# ===== Avisos: termos fora da base =====

_TERMOS_AVISO = (
    "event_id",
    "dedup",
    "deduplicado",
    "nativo",
    "nativa",
    "enriquece o pixel",
    "enriquecem o pixel",
    "enriquece os dados do cliente",
    "checkout transparente",
    "recuperacao 24/7",
    "uma assinatura a menos",
    "elimina 3 ferramentas",
    "elimina 2 ferramentas",
    "elimina 1 ferramenta",
)

# Causalidade de resultado: a métrica cai/sobe PORQUE algo acontece.
# O conector causal ("porque", "por isso", "já que") é obrigatório: sem ele,
# "a venda cai na Eduzz" é só o fato de onde a venda acontece, não uma
# promessa de queda de vendas.
_CAUSALIDADE = re.compile(
    r"\b(cpa|roi|conversao|vendas|receita|resultado)\b"
    r"[^.!?\n]{0,60}?"
    r"\b(porque|por isso|por causa|quando|desde que)\b"
    r"[^.!?\n]{0,60}?"
    r"\b(cai|caiu|cair|sobe|subiu|sobem|melhora|melhorou|aumenta|sobe)\b"
)
_CAUSALIDADE_DIRETA = re.compile(
    r"\b(cpa|roi|conversao|vendas|receita|resultado)\b"
    r"\s+(vai\s+)?(cai|caiu|cair|sobe|subiu|sobem|melhora|melhorou|aumenta)\b"
)
_POSSIBILIDADE = ("tende a", "tende", "pode", "poder", "potencial", "em geral", "costuma")


def _regra_termos_fora(texto: str) -> list[Achado]:
    normalizado = _limiar(texto)
    achados: list[Achado] = []
    for expressao in _TERMOS_AVISO:
        if _busca_frase(normalizado, expressao):
            achados.append(
                Achado(
                    nivel=NIVEL_AVISO,
                    regra=REGRA_TERMO_FORA,
                    trecho=expressao,
                    mensagem=f"Termo fora da base ou com status 'confirmar': {expressao!r}.",
                )
            )
    return achados


def _regra_visual_resultado(texto: str) -> list[Achado]:
    normalizado = _limiar(texto)
    achados: list[Achado] = []

    if _busca_frase(normalizado, "grafico de cpa caindo"):
        achados.append(
            Achado(
                nivel=NIVEL_AVISO,
                regra=REGRA_VISUAL_RESULTADO,
                trecho="gráfico de CPA caindo",
                mensagem="Visual sugere resultado; exige revisão humana.",
            )
        )

    return achados


def _regra_causalidade(texto: str) -> list[Achado]:
    normalizado = _limiar(texto)
    achados: list[Achado] = []

    if any(palavra in normalizado for palavra in _POSSIBILIDADE):
        return achados

    achado = _CAUSALIDADE.search(normalizado) or _CAUSALIDADE_DIRETA.search(normalizado)
    if achado:
        trecho = achado.group(0)
        achados.append(
            Achado(
                nivel=NIVEL_AVISO,
                regra=REGRA_CAUSALIDADE,
                trecho=trecho,
                mensagem="Causalidade de resultado sem linguagem de possibilidade ('tende a', 'pode').",
            )
        )

    return achados


# ===== Aviso: integração Fuzenix ↔ Eduzz =====

_INTEGRACAO_ASSERCAO = (
    "quando os dois se falam",
    "os dois se falam",
    "integracao funciona",
    "integracao nativa",
    "conecta com a eduzz",
    "integracao entre fuzenix e eduzz",
)


def _regra_integracao(texto: str, integracao_confirmada: bool) -> list[Achado]:
    if integracao_confirmada:
        return []

    normalizado = _limiar(texto)
    achados: list[Achado] = []

    for expressao in _INTEGRACAO_ASSERCAO:
        if _busca_frase(normalizado, expressao):
            achados.append(
                Achado(
                    nivel=NIVEL_AVISO,
                    regra=REGRA_INTEGRACAO,
                    trecho=expressao,
                    mensagem="A integração Fuzenix ↔ Eduzz está com status 'confirmar'; exige revisão humana.",
                )
            )
            break

    return achados


# ===== Linter =====


class LinterCompliance:
    """Linter determinístico. Sem LLM, sem rede."""

    def __init__(self, integracao_confirmada: bool = False) -> None:
        self.integracao_confirmada = integracao_confirmada

    @classmethod
    def da_base(cls, base: Any = None) -> "LinterCompliance":
        """Cria o linter lendo o status da integração na base de conhecimento.

        Se a integração estiver com status ``confirmar``, a regra de integração
        avisa. Se estiver ``confirmado``, a regra fica muda.
        """
        if base is None:
            from escritorio.ia.conhecimento import carregar_base

            base = carregar_base()

        para_confirmar = base.listar_por_categoria("integracao")
        integracao_confirmada = any(fato.status == STATUS_CONFIRMADO for fato in para_confirmar)
        return cls(integracao_confirmada=integracao_confirmada)

    # ===== API de texto =====

    def lintar(self, texto: str) -> list[Achado]:
        """Achados de um texto solto."""
        if not texto or not texto.strip():
            return []

        achados: list[Achado] = []
        achados.extend(_regra_promessa(texto))
        achados.extend(_regra_absoluto(texto))
        achados.extend(_regra_hashtags(texto))
        achados.extend(_regra_termos_fora(texto))
        achados.extend(_regra_visual_resultado(texto))
        achados.extend(_regra_causalidade(texto))
        achados.extend(_regra_integracao(texto, self.integracao_confirmada))
        return achados

    # ===== API de item =====

    def lintar_item(self, item: Any) -> list[Achado]:
        """Achados de um item já validado pelo esquema do PASSO 2."""
        achados = list(self.lintar(self._texto_do_item(item)))

        slides = getattr(item, "slides", None)
        if slides:
            achados.extend(_regra_slides(slides))

        if getattr(item, "eh_afiliado", False) and not self._tem_divulgacao(item):
            achados.append(
                Achado(
                    nivel=NIVEL_BLOQUEIA,
                    regra=REGRA_AFILIADO,
                    trecho=self._texto_do_item(item),
                    mensagem="Conteúdo de afiliado sem divulgação: use '#publi' ou 'link de afiliado'.",
                )
            )

        return achados

    # ===== Auxiliares =====

    def _tem_divulgacao(self, item: Any) -> bool:
        from escritorio.ia.schemas_social import Divulgacao

        return Divulgacao.detectado(self._texto_do_item(item))

    def _texto_do_item(self, item: Any) -> str:
        partes: list[str] = []

        for atributo in ("tema", "headline", "corpo", "cta", "palavra_cta"):
            valor = getattr(item, atributo, None)
            if isinstance(valor, str):
                partes.append(valor)

        for atributo in ("ganchos", "hashtags", "avisos"):
            valores = getattr(item, atributo, None)
            if isinstance(valores, list):
                partes.extend(str(valor) for valor in valores)

        for bloco in getattr(item, "blocos", None) or []:
            for atributo in ("tempo", "fala", "visual"):
                valor = getattr(bloco, atributo, None)
                if isinstance(valor, str):
                    partes.append(valor)

        for slide in getattr(item, "slides", None) or []:
            for atributo in ("titulo", "corpo"):
                valor = getattr(slide, atributo, None)
                if isinstance(valor, str):
                    partes.append(valor)

        return "\n".join(partes)

    # ===== Filtros =====

    @staticmethod
    def bloqueios(achados: Iterable[Achado]) -> list[Achado]:
        return [achado for achado in achados if achado.nivel == NIVEL_BLOQUEIA]

    @staticmethod
    def aviso(achados: Iterable[Achado]) -> list[Achado]:
        return [achado for achado in achados if achado.nivel == NIVEL_AVISO]

    @staticmethod
    def tem_bloqueio(achados: Iterable[Achado]) -> bool:
        return any(achado.nivel == NIVEL_BLOQUEIA for achado in achados)


def linter_texto(texto: str) -> list[Achado]:
    """Atalho: linta um texto solto com as regras padrão."""
    return LinterCompliance().lintar(texto)


def lintar_item(item: Any) -> list[Achado]:
    """Atalho: linta um item do PASSO 2 com as regras padrão."""
    return LinterCompliance().lintar_item(item)
