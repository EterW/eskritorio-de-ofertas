"""Container dos serviços que a interface usa (montado uma vez, no início do app).

A interface só fala com estes serviços; eles é que conversam com o
orquestrador, o pipeline NSI, o Radar, o disco e o Ollama local.
"""

from __future__ import annotations

import logging
import queue
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config.settings import Settings
from ..ia.client import OllamaClient
from ..orquestrador.agents import AGENT_DEFINITIONS
from ..orquestrador.events import OfficeEvent
from ..orquestrador.nsi_material import GeradorMaterial
from ..orquestrador.nsi_pipeline import EventoProgresso, PipelineNSI
from ..orquestrador.radar_distribuicao import (
    DEST_ANALISE,
    DEST_DIRETOR,
    DEST_MENSAGEIRO,
    DEST_RISCO,
    DEST_SOCIAL,
    CaixaAgentes,
)
from ..ui.trabalhos import Executor
from ..ui.vida import VidaEscritorio
from .agentes import ServicoAgentes
from .configuracoes import PASTA_PADRAO, ServicoConfiguracoes
from .nsi import ServicoNSI
from .radar import ServicoRadar
from .relatorios import ServicoRelatorios

logger = logging.getLogger(__name__)

MODELO_LOCAL = "qwen3:4b-instruct"
PASTA_EXPORTACAO = "exportados"


@dataclass(slots=True)
class Servicos:
    executor: Executor
    nsi: ServicoNSI
    relatorios: ServicoRelatorios
    agentes: ServicoAgentes
    config: ServicoConfiguracoes
    pasta_exportacao: Path
    radar: ServicoRadar | None = None
    fabrica_gerador: Callable[[], Any] = field(default=lambda: GeradorMaterial(None, MODELO_LOCAL))
    relatorio_selecionado: Path | None = None

    def gerador_material(self) -> Any:
        return self.fabrica_gerador()

    def agente_radar_ativo(self) -> str | None:
        return self.radar.agente_ativo() if self.radar is not None else None

    def iniciar(self) -> None:
        self.agentes.iniciar()

    def encerrar(self) -> bool:
        """Cancela trabalhos, para o orquestrador e junta as threads. True se todas terminaram."""
        self.nsi.cancelar()
        if self.radar is not None:
            self.radar.cancelar()
        terminou = self.executor.encerrar()
        self.agentes.parar()
        return terminou


def ids_agentes() -> tuple[str, ...]:
    return tuple(str(a["id"]) for a in AGENT_DEFINITIONS)


def criar_servicos(settings: Settings, *, com_orquestrador: bool = True, pasta_config: Path = PASTA_PADRAO) -> Servicos:
    """Monta os serviços reais. ``com_orquestrador=False`` sobe sem banco nem agentes (testes)."""
    executor = Executor()

    def cliente() -> OllamaClient:
        return OllamaClient(settings.ollama_url, settings.ollama_timeout_seconds)

    def fabrica_pipeline(fila: queue.Queue[EventoProgresso]) -> PipelineNSI:
        return PipelineNSI(fila=fila, cliente_llm=cliente(), modelo_llm=MODELO_LOCAL, pocket_cap=settings.pocket_cap)

    orquestrador: Any = None
    fila_eventos: queue.Queue[OfficeEvent] | None = None
    if com_orquestrador:
        from ..dados.database import create_database
        from ..dados.repository import Repository
        from ..orquestrador.orchestrator import OfficeOrchestrator

        fila_eventos = queue.Queue()
        repositorio = Repository(create_database(settings.db_path))
        orquestrador = OfficeOrchestrator(repositorio, settings, fila_eventos)

    nsi = ServicoNSI(executor, settings.reports_dir, fabrica_pipeline,
                     caminho_inbox=settings.data_dir / "ofertas_inbox.txt")
    agentes = ServicoAgentes(orquestrador, fila_eventos, VidaEscritorio())
    config = ServicoConfiguracoes(pasta_config, agentes_validos=ids_agentes())
    radar = ServicoRadar(executor, pasta_config=Path(pasta_config), pasta_dados=settings.data_dir,
                         reports_dir=settings.reports_dir,
                         destinos=destinos_radar(nsi, CaixaAgentes(settings.data_dir / "caixa_agentes.json"),
                                                 orquestrador),
                         config_mudou=config.recarregar)
    return Servicos(
        executor=executor,
        nsi=nsi,
        relatorios=ServicoRelatorios(settings.reports_dir),
        agentes=agentes,
        config=config,
        pasta_exportacao=settings.reports_dir / PASTA_EXPORTACAO,
        radar=radar,
        fabrica_gerador=lambda: GeradorMaterial(cliente(), MODELO_LOCAL),
    )


def destinos_radar(nsi: ServicoNSI, caixa: CaixaAgentes, orquestrador: Any) -> dict[str, Callable[[dict[str, Any]], None]]:
    """Para onde vai cada resultado do Radar (cada agente recebe só o seu pedaço).

    Análise de Ofertas: a lista de ofertas. Revisor de Risco, Social Media e Diretor: caixa interna dos
    agentes. Mensageiro: fila existente do orquestrador no canal LOCAL (sem rede) + ``flush``; sem
    orquestrador, a caixa interna.
    """

    def para_analise(payload: dict[str, Any]) -> None:
        erro = nsi.adicionar_radar(payload)
        if erro and "já está" not in erro:
            raise ValueError(erro)

    def para_mensageiro(payload: dict[str, Any]) -> None:
        if orquestrador is None:
            caixa.entregar(DEST_MENSAGEIRO, payload)
            return
        orquestrador.queue_message(str(payload.get("resumo", "")), channel="LOCAL")
        orquestrador.flush_messages()

    return {
        DEST_ANALISE: para_analise,
        DEST_RISCO: lambda p: caixa.entregar(DEST_RISCO, p),
        DEST_SOCIAL: lambda p: caixa.entregar(DEST_SOCIAL, p),
        DEST_DIRETOR: lambda p: caixa.entregar(DEST_DIRETOR, p),
        DEST_MENSAGEIRO: para_mensageiro,
    }
