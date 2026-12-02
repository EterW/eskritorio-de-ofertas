"""Definição e simulação dos funcionários da Fase 1."""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ..dados.repository import Repository

logger = logging.getLogger(__name__)

STATUS_TRABALHANDO = "TRABALHANDO"
STATUS_REUNIAO = "REUNIÃO"
STATUS_APROVACAO = "ESPERANDO APROVAÇÃO"
STATUS_PARADO = "PARADO"
STATUS_ERRO = "ERRO"

AGENT_DEFINITIONS: list[dict[str, str]] = [
    {"id": "diretor", "name": "Diretor", "role": "Orquestrador"},
    {"id": "minerador", "name": "Minerador", "role": "Ofertas em alta"},
    {"id": "tendencias", "name": "Tendências", "role": "Nichos e sinais"},
    {"id": "funil", "name": "Funil", "role": "Análise de página"},
    {"id": "numeros", "name": "Números", "role": "CPC, CPA e ROAS"},
    {"id": "verificador", "name": "Verificador", "role": "Validade e golpes"},
    {"id": "clonador", "name": "Clonador", "role": "Criativos originais"},
    {"id": "professor", "name": "Professor", "role": "Tráfego e teste"},
    {"id": "tesoureiro", "name": "Tesoureiro", "role": "Caixa e meta"},
    {"id": "compliance", "name": "Compliance", "role": "Políticas e direitos"},
    {"id": "mensageiro", "name": "Mensageiro", "role": "Telegram e Discord"},
    {"id": "arquivista", "name": "Arquivista", "role": "Histórico e briefings"},
    {"id": "analista_metricas", "name": "Analista", "role": "Métricas e ROAS"},
    {"id": "social", "name": "Social", "role": "Roteiros e posts"},
    {"id": "radar", "name": "Radar", "role": "Reclamações"},
]

# Agentes que têm versão REAL; quando os reais estão ligados, a versão simulada não roda.
REAL_AGENT_IDS: tuple[str, ...] = ("minerador", "tendencias", "analista_metricas")

# Área útil do escritório (pixels da cena base). Nenhum posto pode ficar fora dela.
OFFICE_BOUNDS: tuple[int, int, int, int] = (40, 80, 860, 600)  # x_min, y_min, x_max, y_max

# Cada posição é o posto de trabalho no pixels do escritório.
AGENT_POSITIONS: dict[str, tuple[int, int]] = {
    "diretor": (755, 505),
    "minerador": (120, 290),
    "tendencias": (225, 335),
    "funil": (330, 375),
    "numeros": (435, 415),
    "verificador": (540, 455),
    "clonador": (185, 455),
    "professor": (310, 500),
    "tesoureiro": (435, 540),
    "compliance": (560, 575),
    "mensageiro": (555, 300),
    "arquivista": (175, 565),
    "analista_metricas": (440, 300),
    "social": (505, 365),
    "radar": (225, 245),  # agente 15 (Radar de Reclamações): mesa própria perto da copa
}

# ===== Equipe dinâmica (Fase I4: contratar e demitir) =====
# Os dicionários acima são a equipe ATUAL (mutáveis). As cópias "BASE" guardam a
# equipe original para restaurar. Toda mesa do escritório é um POSTO: os postos
# originais + duas vagas extras. Mesa sem ninguém continua desenhada (mesa vaga).
DEFINICOES_BASE: list[dict[str, str]] = [dict(d) for d in AGENT_DEFINITIONS]
POSICOES_BASE: dict[str, tuple[int, int]] = dict(AGENT_POSITIONS)
VAGAS: dict[str, tuple[int, int]] = {"vaga_1": (330, 250), "vaga_2": (660, 330)}
POSTOS: dict[str, tuple[int, int]] = {
    **{k: v for k, v in POSICOES_BASE.items() if k != "diretor"},
    **VAGAS,
}
# Quem nunca sai (o escritório para sem eles) e os que têm versão real.
NUCLEO: frozenset[str] = frozenset({"diretor", "minerador", "verificador", "compliance", "tesoureiro", "mensageiro"})
MAX_EQUIPE = 1 + len(POSTOS)   # Diretor + uma pessoa por mesa
MIN_EQUIPE = 8


def postos_livres() -> list[str]:
    ocupadas = set(AGENT_POSITIONS.values())
    return [pid for pid, pos in POSTOS.items() if pos not in ocupadas]


def registrar_agente(definicao: dict[str, str], posto: str, tarefas: list[str] | None = None) -> tuple[int, int]:
    """Coloca alguém numa mesa livre. Devolve a posição."""
    if posto not in POSTOS or posto not in postos_livres():
        raise ValueError(f"Mesa indisponível: {posto}")
    aid = definicao["id"]
    if aid in AGENT_POSITIONS:
        raise ValueError(f"{aid} já está no escritório")
    AGENT_POSITIONS[aid] = POSTOS[posto]
    if not any(d["id"] == aid for d in AGENT_DEFINITIONS):
        AGENT_DEFINITIONS.append({"id": aid, "name": definicao["name"], "role": definicao["role"]})
    if tarefas:
        TASKS_BY_AGENT[aid] = list(tarefas)
    return AGENT_POSITIONS[aid]


def remover_agente(aid: str) -> None:
    """Tira alguém do escritório (a mesa fica vaga). O nome continua conhecido para o histórico."""
    if aid in NUCLEO:
        raise ValueError(f"{aid} é do núcleo e não pode sair")
    AGENT_POSITIONS.pop(aid, None)


def restaurar_equipe_base() -> None:
    """Volta à equipe original (usado ao encerrar e nos testes)."""
    AGENT_POSITIONS.clear()
    AGENT_POSITIONS.update(POSICOES_BASE)
    AGENT_DEFINITIONS[:] = [dict(d) for d in DEFINICOES_BASE]


def nome_do_agente(aid: str) -> str:
    for item in AGENT_DEFINITIONS:
        if item["id"] == aid:
            return item["name"]
    return aid


TASKS_BY_AGENT: dict[str, list[str]] = {
    "diretor": ["Aguardando o próximo pedido", "Organizando as tarefas do dia"],
    "minerador": ["Simulando busca de anúncios", "Comparando sinais de escala"],
    "tendencias": ["Simulando leitura de nicho", "Organizando regiões-alvo"],
    "funil": ["Simulando mapa de página", "Separando preço e bônus"],
    "numeros": ["Simulando faixa de CPC", "Calculando margem possível"],
    "verificador": ["Simulando checagem de página", "Revisando sinais de golpe"],
    "clonador": ["Simulando novo criativo", "Preparando headlines originais"],
    "professor": ["Simulando checklist de anúncio", "Lembrando do teste de R$ 150"],
    "tesoureiro": ["Simulando fluxo de caixa", "Acompanhando a meta"],
    "compliance": ["Simulando revisão de política", "Checando material original"],
    "mensageiro": ["Aguardando configuração do bot", "Simulando entrega de alerta"],
    "arquivista": ["Simulando arquivo do dia", "Preparando histórico"],
    "analista_metricas": ["Simulando leitura de métricas", "Comparando CPA e ROAS"],
}


def contar_agentes(agents: list[dict[str, Any]]) -> dict[str, int]:
    """Contagem honesta para o painel.

    - ativos: TRABALHANDO ou REUNIÃO (e não pausados)
    - aguardando_voce: ESPERANDO APROVAÇÃO (depende do dono, não está trabalhando)
    - parados: PARADO, ERRO ou pausados
    """
    ativos = aguardando = parados = 0
    for item in agents:
        status = item.get("status")
        if item.get("paused") or status in (STATUS_PARADO, STATUS_ERRO):
            parados += 1
        elif status == STATUS_APROVACAO:
            aguardando += 1
        elif status in (STATUS_TRABALHANDO, STATUS_REUNIAO):
            ativos += 1
        else:
            parados += 1
    return {"active_agents": ativos, "waiting_agents": aguardando, "stopped_agents": parados}


@dataclass(slots=True)
class AgentRuntime:
    agent_id: str
    x: float
    y: float
    target_x: float
    target_y: float
    status: str = STATUS_PARADO
    paused: bool = False
    tick: int = 0


class AgentSimulator:
    """Simula estados e movimentos; será substituído por conectores reais."""

    def __init__(self, repository: Repository, emit, rng: random.Random | None = None) -> None:
        self.repository = repository
        self.emit = emit
        self.rng = rng or random.Random(20261124)
        self.runtimes: dict[str, AgentRuntime] = {}
        # 0 = sem trabalho (mais pausas), 1 = afogado (quase todos digitando). O RH atualiza.
        self.demanda: Callable[[], float] = lambda: 0.5
        # Etapa de squad em andamento: o agente fica TRABALHANDO com essa tarefa até terminar.
        self.tarefa_fixa: dict[str, str] = {}
        for definition in AGENT_DEFINITIONS:
            if definition["id"] not in AGENT_POSITIONS:
                continue  # desligado: tem histórico, mas não tem mesa
            x, y = AGENT_POSITIONS[definition["id"]]
            self.runtimes[definition["id"]] = AgentRuntime(
                agent_id=definition["id"], x=float(x), y=float(y), target_x=float(x), target_y=float(y)
            )

    async def run(self, agent_id: str) -> None:
        runtime = self.runtimes[agent_id]
        while True:
            # Cada estado dura de verdade (antes trocava a cada 2,5–6 s e o
            # escritório virava um formigueiro de gente andando).
            await asyncio.sleep(self.duracao_estado(runtime.status))
            if self.runtimes.get(agent_id) is not runtime:
                return  # foi desligado enquanto esperava
            if runtime.paused:
                self._set_status(runtime, STATUS_PARADO, "Pausado pelo Diretor")
                continue
            runtime.tick += 1
            if agent_id in self.tarefa_fixa:
                status, task = STATUS_TRABALHANDO, self.tarefa_fixa[agent_id]
            else:
                status = self._next_status(runtime)
                task = self.rng.choice(TASKS_BY_AGENT.get(agent_id, ["Executando tarefa simulada"]))
            self._set_status(runtime, status, task)
            self._move_towards(runtime, status)
            self.repository.update_agent(
                agent_id,
                status=status,
                current_task=task,
                last_action=task,
                paused=False,
            )
            self.repository.add_agent_log(agent_id, task)
            self.emit_agent(runtime)

    # Quanto tempo (s) cada estado costuma durar.
    DURACAO_S = {
        STATUS_TRABALHANDO: (40.0, 120.0),
        STATUS_PARADO: (15.0, 40.0),
        STATUS_REUNIAO: (30.0, 60.0),
        STATUS_APROVACAO: (20.0, 45.0),
        STATUS_ERRO: (8.0, 15.0),
    }
    # Peso de cada próximo estado: quase sempre na mesa trabalhando; andar é exceção.
    PESOS = (
        (STATUS_TRABALHANDO, 75),
        (STATUS_PARADO, 13),
        (STATUS_REUNIAO, 7),
        (STATUS_APROVACAO, 5),
    )
    MAX_EM_REUNIAO = 3
    MAX_NA_FILA = 2

    def duracao_estado(self, status: str) -> float:
        lo, hi = self.DURACAO_S.get(status, (20.0, 60.0))
        return self.rng.uniform(lo, hi)

    def _next_status(self, runtime: AgentRuntime) -> str:
        # Depois de reunião/fila/erro, volta para a mesa (não emenda duas caminhadas).
        if runtime.status in (STATUS_REUNIAO, STATUS_APROVACAO, STATUS_ERRO):
            return STATUS_TRABALHANDO
        if runtime.tick % 23 == 0:
            return STATUS_ERRO
        estados, pesos = zip(*self.PESOS)
        d = max(0.0, min(1.0, self.demanda()))
        ajuste = {STATUS_TRABALHANDO: 55 + 35 * d, STATUS_PARADO: 30 - 26 * d}
        pesos = tuple(ajuste.get(e, p) for e, p in zip(estados, pesos, strict=True))
        status = self.rng.choices(estados, weights=pesos, k=1)[0]
        ocupados = sum(1 for r in self.runtimes.values() if r is not runtime and r.status == status)
        if status == STATUS_REUNIAO and ocupados >= self.MAX_EM_REUNIAO:
            return STATUS_TRABALHANDO
        if status == STATUS_APROVACAO and ocupados >= self.MAX_NA_FILA:
            return STATUS_TRABALHANDO
        return status

    def _set_status(self, runtime: AgentRuntime, status: str, action: str) -> None:
        runtime.status = status
        self.repository.update_agent(
            runtime.agent_id,
            status=status,
            current_task=action,
            last_action=action,
        )

    def _move_towards(self, runtime: AgentRuntime, status: str) -> None:
        base_x, base_y = AGENT_POSITIONS.get(runtime.agent_id, (runtime.x, runtime.y))
        if runtime.agent_id == "mensageiro" and status == STATUS_TRABALHANDO:
            # O Mensageiro sai pela porta durante a entrega simulada.
            runtime.target_x = 28 + (self.rng.randint(-5, 5))
            runtime.target_y = 300 + (self.rng.randint(-8, 8))
        elif status == STATUS_REUNIAO:
            runtime.target_x = 670 + (self.rng.randint(-45, 45))
            runtime.target_y = 175 + (self.rng.randint(-20, 20))
        elif status == STATUS_APROVACAO:
            runtime.target_x = 750 + (self.rng.randint(-25, 25))
            runtime.target_y = 470 + (self.rng.randint(-15, 15))
        else:
            runtime.target_x = float(base_x)
            runtime.target_y = float(base_y)

    def _move_step(self, runtime: AgentRuntime) -> None:
        dx = runtime.target_x - runtime.x
        dy = runtime.target_y - runtime.y
        distance = max(abs(dx), abs(dy))
        if distance > 1:
            step = min(2.2, distance * 0.16)
            runtime.x += dx / distance * step
            runtime.y += dy / distance * step

    def emit_agent(self, runtime: AgentRuntime) -> None:
        self._move_step(runtime)
        self.emit(
            {
                "agent_id": runtime.agent_id,
                "status": runtime.status,
                "x": runtime.x,
                "y": runtime.y,
                "target_x": runtime.target_x,
                "target_y": runtime.target_y,
            }
        )

    def all_snapshots(self) -> list[dict[str, Any]]:
        snapshots: list[dict[str, Any]] = []
        for runtime in self.runtimes.values():
            self._move_step(runtime)
            snapshots.append(
                {
                    "agent_id": runtime.agent_id,
                    "status": runtime.status,
                    "x": runtime.x,
                    "y": runtime.y,
                    "target_x": runtime.target_x,
                    "target_y": runtime.target_y,
                    "paused": runtime.paused,
                }
            )
        return snapshots

    def adicionar(self, agent_id: str) -> AgentRuntime:
        """Novo contratado: cria o estado (quem chama cria a tarefa ``run``)."""
        x, y = AGENT_POSITIONS[agent_id]
        runtime = AgentRuntime(agent_id=agent_id, x=float(x), y=float(y), target_x=float(x), target_y=float(y))
        self.runtimes[agent_id] = runtime
        return runtime

    def remover(self, agent_id: str) -> None:
        self.runtimes.pop(agent_id, None)

    def toggle(self, agent_id: str) -> AgentRuntime | None:
        runtime = self.runtimes.get(agent_id)
        if runtime is None:
            return None
        runtime.paused = not runtime.paused
        if runtime.paused:
            self._set_status(runtime, STATUS_PARADO, "Pausado pelo Diretor")
        else:
            self._set_status(runtime, STATUS_TRABALHANDO, "Retomado pelo Diretor")
        return runtime
