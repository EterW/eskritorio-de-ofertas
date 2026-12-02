"""Radar de Reclamações — extrator de produto, classificador e ranking.

Tudo por regras primeiro; o LLM local só desempata o produto quando as regras
não acham nome (função injetável). Todo número do ranking sai como
:class:`Metrica` com origem: contagens são ``medido``; crescimento e nota de
oportunidade são ``estimado``.
"""

from __future__ import annotations

import logging
import unicodedata
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from difflib import SequenceMatcher
from typing import Any

from ..ia.nsi_schema import ORIGEM_ESTIMADO, ORIGEM_MEDIDO, Metrica

logger = logging.getLogger(__name__)

# ----------------------------------------------------------------- categorias

CAT_ACESSO = "acesso não liberado"
CAT_REEMBOLSO = "reembolso"
CAT_COBRANCA = "cobrança indevida"
CAT_NAO_ENTREGUE = "produto não entregue"
CAT_ENGANOSA = "propaganda enganosa"
CAT_QUALIDADE = "qualidade"
CAT_SUPORTE = "suporte"
CAT_OUTROS = "outros"
CATEGORIAS = (CAT_ACESSO, CAT_REEMBOLSO, CAT_COBRANCA, CAT_NAO_ENTREGUE, CAT_ENGANOSA, CAT_QUALIDADE, CAT_SUPORTE,
              CAT_OUTROS)
GRAVES = frozenset({CAT_ACESSO, CAT_COBRANCA, CAT_NAO_ENTREGUE, CAT_ENGANOSA})

# Ordem importa: a primeira regra que casar decide.
REGRAS_CATEGORIA: tuple[tuple[str, tuple[str, ...]], ...] = (
    (CAT_ENGANOSA, ("enganos", "golpe", "fraude", "promessa falsa", "mentira", "piramide")),
    (CAT_COBRANCA, ("cobranca", "cobrado", "cobraram", "duplicad", "indevid", "fatura", "assinatura cancelada")),
    (CAT_REEMBOLSO, ("reembolso", "estorno", "devolucao", "devolver o dinheiro", "garantia")),
    (CAT_NAO_ENTREGUE, ("nao entregue", "nao recebi", "nao chegou", "nunca recebi", "sem entrega")),
    (CAT_ACESSO, ("acesso", "liberad", "login", "nao consigo entrar", "area de membros", "senha")),
    (CAT_SUPORTE, ("suporte", "atendimento", "nao respond", "sem resposta", "descaso")),
    (CAT_QUALIDADE, ("qualidade", "ruim", "pessimo", "fraco", "desatualizad", "superficial")),
)

# ----------------------------------------------------------------- produto

PALAVRAS_GENERICAS = frozenset({
    "curso", "cursos", "ebook", "e-book", "mentoria", "treinamento", "programa", "produto", "comunidade",
    "assinatura", "app", "aplicativo", "infoproduto", "plataforma", "o", "a", "do", "da", "no", "na",
})
PALAVRAS_DE_QUEIXA = frozenset({
    "cobranca", "reembolso", "acesso", "compra", "pagamento", "cancelamento", "atendimento", "suporte", "problema",
    "golpe", "estorno", "pedido", "cartao", "boleto", "pix", "conta", "cadastro", "nao", "sem", "falta",
})
SEPARADORES_PRODUTO = (":", " - ", " – ", "|")
SIMILARIDADE_MIN = 0.82
SEM_PRODUTO = "(produto não identificado)"


def normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return " ".join(sem_acento.lower().split())


def classificar(titulo: str) -> str:
    """Categoria por regra de palavra-chave (sem LLM)."""
    texto = normalizar(titulo)
    for categoria, chaves in REGRAS_CATEGORIA:
        if any(chave in texto for chave in chaves):
            return categoria
    return CAT_OUTROS


def _nome_no_inicio(trecho: str) -> str:
    """Sequência inicial de palavras com maiúscula ou número (ex.: "Método Turbo", "Dieta 21 Dias")."""
    palavras = trecho.split()
    while palavras and normalizar(palavras[0]) in PALAVRAS_GENERICAS:
        palavras = palavras[1:]
    nome: list[str] = []
    for palavra in palavras:
        limpa = palavra.strip(".,;!?\"'()")
        if limpa and (limpa[0].isupper() or limpa[0].isdigit()):
            nome.append(limpa)
        else:
            break
    if not nome or (len(nome) == 1 and normalizar(nome[0]) in PALAVRAS_DE_QUEIXA):
        return ""
    return " ".join(nome)


def extrair_produto(titulo: str, plataforma: str = "",
                    desempate: Callable[[str], str] | None = None) -> str:
    """Nome do produto no título da reclamação; regras primeiro, LLM só desempata."""
    texto = titulo.replace(plataforma, " ").strip() if plataforma else titulo.strip()
    for separador in SEPARADORES_PRODUTO:
        if separador in texto:
            antes = texto.split(separador, 1)[0]
            achado = _nome_no_inicio(antes) or " ".join(
                p for p in antes.split() if normalizar(p) not in PALAVRAS_GENERICAS)
            if achado and normalizar(achado) not in PALAVRAS_DE_QUEIXA:
                return achado
    achado = _nome_no_inicio(texto)
    if achado:
        return achado
    if desempate is not None:
        try:
            return desempate(titulo).strip()
        except Exception:  # LLM fora do ar: fica sem produto, nunca derruba a análise
            logger.warning("Desempate de produto pelo LLM falhou", exc_info=True)
    return ""


def agrupar_produtos(nomes: list[str]) -> dict[str, str]:
    """Mapa nome → nome canônico: junta grafias parecidas ("Método Turbo" e "metodo turbo")."""
    canonicos: list[str] = []
    contagem = Counter(n for n in nomes if n)
    mapa: dict[str, str] = {}
    for nome, _ in contagem.most_common():
        alvo = normalizar(nome)
        for canonico in canonicos:
            base = normalizar(canonico)
            if alvo == base or alvo in base or base in alvo or \
                    SequenceMatcher(None, alvo, base).ratio() >= SIMILARIDADE_MIN:
                mapa[nome] = canonico
                break
        else:
            canonicos.append(nome)
            mapa[nome] = nome
    return mapa


# ----------------------------------------------------------------- ranking

CLASSE_OPORTUNIDADE = "OPORTUNIDADE"
CLASSE_OBSERVAR = "OBSERVAR"
CLASSE_ALERTA = "ALERTA"
CLASSE_INSUFICIENTE = "DADOS INSUFICIENTES"
CLASSES = (CLASSE_OPORTUNIDADE, CLASSE_OBSERVAR, CLASSE_ALERTA, CLASSE_INSUFICIENTE)
PLATAFORMAS_REFERENCIA = 3
JANELA_CURTA, JANELA_LONGA = 3, 7


@dataclass(slots=True, frozen=True)
class PesosRanking:
    peso_volume: float = 35
    peso_crescimento: float = 30
    peso_plataformas: float = 15
    peso_gravidade: float = 20
    limite_graves: float = 0.4
    minimo_reclamacoes: int = 3
    oportunidade_min: float = 55
    volume_referencia: float = 20

    @classmethod
    def de_dict(cls, dados: dict[str, Any]) -> PesosRanking:
        campos = {k: v for k, v in dados.items() if k in cls.__dataclass_fields__ and isinstance(v, int | float)}
        return cls(**campos)


@dataclass(slots=True, frozen=True)
class Reclamacao:
    """Só o que a LGPD permite guardar: nada de nome, cidade, e-mail ou telefone do consumidor."""

    plataforma: str
    titulo: str
    produto: str
    categoria: str
    data: date
    status: str
    link: str

    def to_dict(self) -> dict[str, Any]:
        return {"plataforma": self.plataforma, "titulo": self.titulo, "produto": self.produto,
                "categoria": self.categoria, "data": self.data.isoformat(), "status": self.status, "link": self.link}

    @classmethod
    def de_dict(cls, dados: dict[str, Any]) -> Reclamacao:
        return cls(str(dados["plataforma"]), str(dados["titulo"]), str(dados.get("produto", "")),
                   str(dados.get("categoria", CAT_OUTROS)), date.fromisoformat(str(dados["data"])),
                   str(dados.get("status", "")), str(dados.get("link", "")))


@dataclass(slots=True)
class ItemRanking:
    produto: str
    plataformas: list[str]
    volume_3d: Metrica
    volume_7d: Metrica
    crescimento: Metrica
    pct_graves: Metrica
    nota: Metrica
    classe: str
    por_dia: dict[str, int] = field(default_factory=dict)
    categorias: dict[str, int] = field(default_factory=dict)
    links: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"produto": self.produto, "plataformas": list(self.plataformas), "classe": self.classe,
                "volume_3d": self.volume_3d.to_dict(), "volume_7d": self.volume_7d.to_dict(),
                "crescimento": self.crescimento.to_dict(), "pct_graves": self.pct_graves.to_dict(),
                "nota": self.nota.to_dict(), "por_dia": dict(self.por_dia), "categorias": dict(self.categorias),
                "links": list(self.links)}


def _medido(valor: float, unidade: str, fonte: str = "Reclame Aqui (páginas lidas)") -> Metrica:
    return Metrica(valor=valor, origem=ORIGEM_MEDIDO, confianca=0.9, fonte=fonte, unidade=unidade)


def _estimado(valor: float, unidade: str, nota: str) -> Metrica:
    return Metrica(valor=valor, origem=ORIGEM_ESTIMADO, confianca=0.5, fonte="fórmula do Radar", unidade=unidade,
                   nota=nota)


def _limitar(valor: float) -> float:
    return max(0.0, min(1.0, valor))


def rankear(reclamacoes: list[Reclamacao], hoje: date, pesos: PesosRanking | None = None) -> list[ItemRanking]:
    """Agrupa por produto e calcula volumes, crescimento, % graves, nota 0–100 e classe."""
    pesos = pesos or PesosRanking()
    mapa = agrupar_produtos([r.produto for r in reclamacoes])
    grupos: dict[str, list[Reclamacao]] = {}
    for r in reclamacoes:
        grupos.setdefault(mapa.get(r.produto, r.produto) or SEM_PRODUTO, []).append(r)
    itens: list[ItemRanking] = []
    for produto, lista in grupos.items():
        idade = [(hoje - r.data).days for r in lista]
        v3 = sum(1 for d in idade if 0 <= d < JANELA_CURTA)
        v7 = sum(1 for d in idade if 0 <= d < JANELA_LONGA)
        anterior = sum(1 for d in idade if JANELA_CURTA <= d < 2 * JANELA_CURTA)
        crescimento = (v3 - anterior) / max(anterior, 1)
        graves = sum(1 for r in lista if r.categoria in GRAVES) / len(lista)
        plataformas = sorted({r.plataforma for r in lista})
        nota = (pesos.peso_volume * _limitar(v7 / pesos.volume_referencia)
                + pesos.peso_crescimento * _limitar(crescimento)
                + pesos.peso_plataformas * _limitar(len(plataformas) / PLATAFORMAS_REFERENCIA)
                + pesos.peso_gravidade * (1 - graves))
        if produto == SEM_PRODUTO or v7 < pesos.minimo_reclamacoes:
            classe = CLASSE_INSUFICIENTE
        elif graves > pesos.limite_graves:
            classe = CLASSE_ALERTA
        elif nota >= pesos.oportunidade_min:
            classe = CLASSE_OPORTUNIDADE
        else:
            classe = CLASSE_OBSERVAR
        por_dia = {(hoje - timedelta(days=d)).isoformat(): sum(1 for x in idade if x == d) for d in range(JANELA_LONGA)}
        itens.append(ItemRanking(
            produto=produto, plataformas=plataformas,
            volume_3d=_medido(v3, "reclamações"), volume_7d=_medido(v7, "reclamações"),
            crescimento=_estimado(round(100 * crescimento, 1), "%",
                                  f"últimos {JANELA_CURTA} dias contra os {JANELA_CURTA} anteriores"),
            pct_graves=_medido(round(100 * graves, 1), "%"),
            nota=_estimado(round(nota, 1), "/100", "pesos em config/radar_reclamacoes.yaml"),
            classe=classe, por_dia=por_dia, categorias=dict(Counter(r.categoria for r in lista)),
            links=[r.link for r in lista if r.link][:5],
        ))
    ordem = {c: i for i, c in enumerate(CLASSES)}
    return sorted(itens, key=lambda i: (ordem[i.classe], -float(i.nota.valor or 0)))
