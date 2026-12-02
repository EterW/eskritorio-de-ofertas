"""Esquemas de saída do agente Social Media (PASSO 2).

Contratos validados em pydantic para os três formatos: ``VideoCurto``,
``Carrossel`` e ``Legenda``. Cada limite da especificação é imposto aqui:

- VideoCurto: ganchos exatamente 3, blocos com tempo/fala/visual, cta,
  hashtags de 3 a 5, duracao_s de 30 a 60.
- Carrossel: 5 a 8 slides, titulo até 40 caracteres, corpo até 3 linhas e
  último slide com CTA.
- Legenda: headline, corpo em parágrafos de 1 a 2 frases, hashtags de 3 a 5.
- Campos comuns: tema, palavra_cta, link, eh_afiliado, status, avisos e
  midia_path. Quando ``eh_afiliado`` é verdadeiro, o texto precisa de
  divulgação ("link de afiliado" ou #publi).

Somente validação de estrutura: o conteúdo de compliance é do linter do
PASSO 3, que é a única validação que vale.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

STATUS_RASCUNHO = "rascunho"
STATUS_APROVADO = "aprovado"
STATUS_REJEITADO = "rejeitado"

STATUS_VALIDOS: tuple[str, ...] = (STATUS_RASCUNHO, STATUS_APROVADO, STATUS_REJEITADO)

FORMATO_VIDEO = "video"
FORMATO_CARROSSEL = "carrossel"
FORMATO_LEGENDA = "legenda"

TITULO_MAX_CARACTERES = 40
CORPO_MAX_LINHAS = 3
HASHTAGS_MIN = 3
HASHTAGS_MAX = 5
GANCHOS_EXATOS = 3
DURACAO_MIN_S = 30
DURACAO_MAX_S = 60
SLIDES_MIN = 5
SLIDES_MAX = 8

_PALAVRA_CTA_PADRAO = "ORBITA"
_LINK_PADRAO = "link da bio"

_DIVULGACAO_PUBLI = re.compile(r"#publi\b", re.IGNORECASE)
_DIVULGACAO_LINK = re.compile(r"link\s+de\s+afiliado", re.IGNORECASE)
_HASHTAG = re.compile(r"^#\w+$")


class Divulgacao:
    """Detecta a divulgação obrigatória de conteúdo de afiliado."""

    @staticmethod
    def detectado(texto: str) -> bool:
        if not texto:
            return False
        return bool(_DIVULGACAO_PUBLI.search(texto) or _DIVULGACAO_LINK.search(texto))


class CamposComuns(BaseModel):
    """Campos compartilhados pelos três formatos."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    tema: str = Field(min_length=1, max_length=300)
    palavra_cta: str = Field(default=_PALAVRA_CTA_PADRAO, min_length=1, max_length=40)
    link: str = Field(default=_LINK_PADRAO, min_length=1, max_length=500)
    eh_afiliado: bool = False
    status: Literal[STATUS_RASCUNHO, STATUS_APROVADO, STATUS_REJEITADO] = STATUS_RASCUNHO
    avisos: list[str] = Field(default_factory=list)
    midia_path: str | None = Field(default=None, max_length=1000)

    @field_validator("status", mode="before")
    @classmethod
    def _normaliza_status(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("avisos")
    @classmethod
    def _valida_avisos(cls, value: list[str]) -> list[str]:
        return [aviso.strip() for aviso in value if aviso and aviso.strip()]


class ItemFormato(CamposComuns):
    """Base dos formatos com hashtags e checagem de divulgação."""

    hashtags: list[str] = Field(min_length=HASHTAGS_MIN, max_length=HASHTAGS_MAX)

    @field_validator("hashtags")
    @classmethod
    def _valida_hashtags(cls, value: list[str]) -> list[str]:
        normalizadas = [tag.strip() for tag in value]
        if any(not tag for tag in normalizadas):
            raise ValueError("hashtags não podem ser vazias")
        invalidas = [tag for tag in normalizadas if not _HASHTAG.match(tag)]
        if invalidas:
            raise ValueError(f"hashtags inválidas: {', '.join(invalidas)}")
        return normalizadas

    def _checar_divulgacao(self, texto: str) -> None:
        """Afiliado exige divulgação no texto."""
        if self.eh_afiliado and not Divulgacao.detectado(texto):
            raise ValueError(
                "eh_afiliado=True exige divulgação no texto: use '#publi' ou 'link de afiliado'"
            )


class BlocoVideo(BaseModel):
    """Trecho do roteiro com marcação de tempo, fala e visual."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    tempo: str = Field(min_length=1, max_length=40)
    fala: str = Field(min_length=1, max_length=800)
    visual: str = Field(min_length=1, max_length=400)


class VideoCurto(ItemFormato):
    """Roteiro de vídeo curto (Reels, Shorts, TikTok)."""

    formato: Literal[FORMATO_VIDEO] = FORMATO_VIDEO
    ganchos: list[str] = Field(min_length=GANCHOS_EXATOS, max_length=GANCHOS_EXATOS)
    blocos: list[BlocoVideo] = Field(min_length=1, max_length=30)
    cta: str = Field(min_length=1, max_length=400)
    duracao_s: int = Field(ge=DURACAO_MIN_S, le=DURACAO_MAX_S)

    @field_validator("ganchos")
    @classmethod
    def _valida_ganchos(cls, value: list[str]) -> list[str]:
        if any(not gancho.strip() for gancho in value):
            raise ValueError("ganchos não podem ser vazios")
        return value

    @model_validator(mode="after")
    def _exige_divulgacao_quando_afiliado(self) -> "VideoCurto":
        self._checar_divulgacao(self._texto_para_busca())
        return self

    def _texto_para_busca(self) -> str:
        partes = [self.cta, self.tema, *self.ganchos]
        partes.extend(bloco.fala for bloco in self.blocos)
        partes.extend(self.hashtags)
        return " ".join(partes)


class Slide(BaseModel):
    """Slide de carrossel."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    titulo: str = Field(min_length=1, max_length=TITULO_MAX_CARACTERES)
    corpo: str = Field(min_length=1, max_length=1200)

    @field_validator("corpo")
    @classmethod
    def _valida_linhas(cls, value: str) -> str:
        linhas = [linha for linha in value.splitlines() if linha.strip()]
        if len(linhas) > CORPO_MAX_LINHAS:
            raise ValueError(f"corpo do slide com {len(linhas)} linhas; máximo é {CORPO_MAX_LINHAS}")
        return value


class Carrossel(ItemFormato):
    """Carrossel de 5 a 8 slides; o último é o CTA."""

    formato: Literal[FORMATO_CARROSSEL] = FORMATO_CARROSSEL
    slides: list[Slide] = Field(min_length=SLIDES_MIN, max_length=SLIDES_MAX)

    @model_validator(mode="after")
    def _ultimo_slide_e_cta(self) -> "Carrossel":
        ultimo = self.slides[-1]
        texto = f"{ultimo.titulo} {ultimo.corpo}"
        if not Divulgacao.detectado(texto) and self.palavra_cta.casefold() not in texto.casefold():
            raise ValueError(
                "o último slide do carrossel precisa ser o CTA (menção à palavra_cta)"
            )
        self._checar_divulgacao(self._texto_para_busca())
        return self

    def _texto_para_busca(self) -> str:
        partes = [self.tema, self.palavra_cta]
        for slide in self.slides:
            partes.extend((slide.titulo, slide.corpo))
        partes.extend(self.hashtags)
        return " ".join(partes)


class Legenda(ItemFormato):
    """Legenda de feed/post único."""

    formato: Literal[FORMATO_LEGENDA] = FORMATO_LEGENDA
    headline: str = Field(min_length=1, max_length=200)
    corpo: str = Field(min_length=1, max_length=4000)

    @field_validator("corpo")
    @classmethod
    def _valida_frases_por_paragrafo(cls, value: str) -> str:
        paragrafos = [paragrafo for paragrafo in value.split("\n\n") if paragrafo.strip()]
        for paragrafo in paragrafos:
            frases = [frase for frase in re.split(r"[.!?]+", paragrafo) if frase.strip()]
            if len(frases) > 2:
                raise ValueError(
                    f"parágrafo com {len(frases)} frases; máximo é 2 por parágrafo"
                )
        return value

    @model_validator(mode="after")
    def _exige_divulgacao_quando_afiliado(self) -> "Legenda":
        self._checar_divulgacao(self._texto_para_busca())
        return self

    def _texto_para_busca(self) -> str:
        return " ".join([self.headline, self.corpo, self.tema, self.palavra_cta, *self.hashtags])
