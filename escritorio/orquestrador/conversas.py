"""Conversas de corredor sobre o trabalho REAL do escritório.

A cada ciclo, escolhe dois agentes livres e monta 2–4 falas a partir do que
está no banco (melhor oferta, nichos quentes, métricas importadas). Se o
Ollama estiver disponível, ele reescreve as falas (tarefa "conversa_ambiente",
que só roda local). Uma trava descarta qualquer fala com número que não esteja
nos dados: a IA não pode inventar CPA, score ou preço.

Limites: no máximo 2 conversas ao mesmo tempo e 4 min de intervalo por agente.
"""

from __future__ import annotations

import json
import logging
import random
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from ..dados.repository import Repository
from .agents import AGENT_DEFINITIONS

logger = logging.getLogger(__name__)

MAX_SIMULTANEAS = 2
COOLDOWN_S = 240.0
DURACAO_ESTIMADA_S = 22.0      # caminhada + falas: tempo em que os dois ficam ocupados
STATUS_LIVRES = {"TRABALHANDO", "PARADO"}
NOMES = {item["id"]: item["name"] for item in AGENT_DEFINITIONS}

# Pares que fazem sentido conversar (quem passa trabalho para quem).
PARES: list[tuple[str, str]] = [
    ("minerador", "verificador"), ("tendencias", "minerador"), ("funil", "numeros"),
    ("numeros", "tesoureiro"), ("clonador", "compliance"), ("professor", "numeros"),
    ("analista_metricas", "numeros"), ("verificador", "compliance"), ("mensageiro", "arquivista"),
    ("tendencias", "clonador"), ("analista_metricas", "professor"), ("arquivista", "diretor"),
]


@dataclass(slots=True)
class Contexto:
    """Fatos reais disponíveis agora. Tudo que aparecer nas falas vem daqui."""

    oferta_nome: str | None = None
    oferta_score: int | None = None
    oferta_simulada: bool = True
    nicho: str | None = None
    nicho_calor: int | None = None
    cpa: float | None = None
    roas: float | None = None
    compras: int | None = None

    def numeros(self) -> set[str]:
        valores: list[str] = []
        for v in (self.oferta_score, self.nicho_calor, self.compras):
            if v is not None:
                valores.append(str(int(v)))
        for v in (self.cpa, self.roas):
            if v is not None:
                valores += [f"{v:.2f}", f"{v:.2f}".replace(".", ","), f"{v:.1f}", f"{v:.1f}".replace(".", ","),
                            str(int(v))]
        return set(valores)


def montar_contexto(repository: Repository, ofertas: list[Any] | None = None) -> Contexto:
    ctx = Contexto()
    try:
        lista = ofertas if ofertas is not None else []
        if lista:
            reais = [o for o in lista if "[SIMULADO]" not in o.name]
            melhor = max(reais or lista, key=lambda o: o.score)
            ctx.oferta_nome = melhor.name.replace("[SIMULADO]", "").strip()
            ctx.oferta_score = int(melhor.score)
            ctx.oferta_simulada = not reais
        nichos = repository.get_top_niches(limit=1)
        if nichos:
            ctx.nicho = nichos[0].niche
            ctx.nicho_calor = int(nichos[0].heat_score)
        funil = repository.resumo_funil(dias=7)
        if funil:
            ctx.cpa = funil.get("cpa")
            ctx.roas = funil.get("roas")
            ctx.compras = funil.get("compras")
    except Exception:
        logger.exception("Falha ao montar contexto das conversas")
    return ctx


def falas_por_template(a: str, b: str, ctx: Contexto, rng: random.Random) -> list[tuple[str, str]]:
    """Falas sem IA. Só usa números que estão no contexto."""
    opcoes: list[list[tuple[str, str]]] = []
    if ctx.oferta_nome:
        selo = " (ainda simulada)" if ctx.oferta_simulada else ""
        opcoes.append([
            (a, f"A melhor oferta agora é {ctx.oferta_nome}{selo}."),
            (b, f"Score {ctx.oferta_score}? Vou checar página e golpe antes de seguir."),
            (a, "Fechado. Te passo os sinais que encontrei."),
        ])
    if ctx.nicho:
        opcoes.append([
            (a, f"O nicho {ctx.nicho} está aquecido: calor {ctx.nicho_calor} de 100."),
            (b, f"Então vale cruzar com as ofertas de {ctx.nicho}."),
        ])
    if ctx.cpa is not None:
        roas = f" e ROAS {ctx.roas:.2f}".replace(".", ",") if ctx.roas is not None else ""
        opcoes.append([
            (a, f"CPA dos últimos 7 dias: R$ {ctx.cpa:.2f}{roas}.".replace(".", ",", 1)),
            (b, "Antes de subir verba, quero ver mais um dia de dados."),
        ])
    if not opcoes:
        opcoes.append([
            (a, "Ainda não temos fonte real configurada."),
            (b, "Enquanto isso, seguimos com as ofertas simuladas para treinar o fluxo."),
        ])
    return rng.choice(opcoes)


_NUMERO = re.compile(r"\d+(?:[.,]\d+)?")


def falas_sao_honestas(falas: list[tuple[str, str]], ctx: Contexto) -> bool:
    """Toda fala só pode citar números presentes nos dados reais."""
    permitidos = ctx.numeros() | {"7", "100"}
    for _, texto in falas:
        for numero in _NUMERO.findall(texto):
            if numero not in permitidos:
                return False
    return True


GeradorIA = Callable[[str, str, Contexto], Awaitable[list[tuple[str, str]] | None]]


class ServicoConversas:
    def __init__(self, repository: Repository, rng: random.Random | None = None,
                 gerador_ia: GeradorIA | None = None) -> None:
        self.repository = repository
        self.rng = rng or random.Random()
        self.gerador_ia = gerador_ia
        self._ultima: dict[str, float] = {}
        self._ocupados_ate: dict[str, float] = {}

    def _ativas(self, agora: float) -> int:
        pares = {aid for aid, ate in self._ocupados_ate.items() if ate > agora}
        return len(pares) // 2

    def escolher_par(self, agentes: list[dict[str, Any]], agora: float | None = None) -> tuple[str, str] | None:
        agora = time.monotonic() if agora is None else agora
        if self._ativas(agora) >= MAX_SIMULTANEAS:
            return None
        livres = {
            str(a["id"]) for a in agentes
            if a.get("status") in STATUS_LIVRES and not a.get("paused")
            and agora - self._ultima.get(str(a["id"]), -1e9) >= COOLDOWN_S
            and self._ocupados_ate.get(str(a["id"]), 0) <= agora
        }
        candidatos = [p for p in PARES if p[0] in livres and p[1] in livres]
        if not candidatos:
            return None
        return self.rng.choice(candidatos)

    async def proxima(self, agentes: list[dict[str, Any]], ofertas: list[Any] | None = None,
                      agora: float | None = None) -> dict[str, Any] | None:
        """Escolhe o par e monta a conversa. Devolve o evento para a UI (ou None)."""
        agora = time.monotonic() if agora is None else agora
        par = self.escolher_par(agentes, agora)
        if par is None:
            return None
        a, b = par
        for aid in par:
            self._ultima[aid] = agora
            self._ocupados_ate[aid] = agora + DURACAO_ESTIMADA_S
        ctx = montar_contexto(self.repository, ofertas)
        falas: list[tuple[str, str]] | None = None
        origem = "modelo"
        if self.gerador_ia is not None:
            try:
                falas = await self.gerador_ia(a, b, ctx)
            except Exception:
                logger.info("Conversa por IA indisponível; usando modelo de falas")
                falas = None
            if falas and not falas_sao_honestas(falas, ctx):
                logger.info("Conversa da IA descartada: citou número que não está nos dados")
                falas = None
            if falas:
                origem = "ia"
        if not falas:
            falas = falas_por_template(a, b, ctx, self.rng)
        resumo = f"{NOMES.get(a, a)} → {NOMES.get(b, b)}: {falas[0][1]}"
        return {"a": a, "b": b, "falas": [{"quem": q, "texto": t} for q, t in falas],
                "resumo": resumo, "origem": origem}


def prompt_conversa(a: str, b: str, ctx: Contexto) -> str:
    fatos = {k: v for k, v in {
        "melhor_oferta": ctx.oferta_nome, "score": ctx.oferta_score,
        "oferta_simulada": ctx.oferta_simulada if ctx.oferta_nome else None,
        "nicho_quente": ctx.nicho, "calor_do_nicho": ctx.nicho_calor,
        "cpa_7d": ctx.cpa, "roas_7d": ctx.roas, "compras_7d": ctx.compras,
    }.items() if v is not None}
    return (
        f"Escreva uma conversa curta de corredor entre {NOMES.get(a, a)} e {NOMES.get(b, b)}, "
        "funcionários de um escritório de marketing de afiliados. 2 a 4 falas, no máximo 90 "
        "caracteres cada, em português do Brasil, sobre o trabalho de hoje. Use SOMENTE estes "
        f"fatos e não invente nenhum número: {json.dumps(fatos, ensure_ascii=False)}. "
        "Responda em JSON: {\"resposta\": \"A: texto\\nB: texto\", \"acao\": \"CONVERSA\", \"fase\": 1}, "
        "com uma fala por linha no formato 'A: texto' ou 'B: texto'."
    )


def interpretar_resposta(texto: str, a: str, b: str) -> list[tuple[str, str]]:
    falas: list[tuple[str, str]] = []
    for linha in texto.splitlines():
        linha = linha.strip()
        m = re.match(r"^(A|B)\s*[:\-]\s*(.+)$", linha)
        if m:
            falas.append((a if m.group(1) == "A" else b, m.group(2).strip()[:110]))
    return falas[:4] if len(falas) >= 2 else []
