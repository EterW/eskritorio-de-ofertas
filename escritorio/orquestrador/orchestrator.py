"""Orquestrador em thread separada com loop asyncio próprio.

A interface só consome snapshots published na fila. Assim, uma chamada lenta
do Ollama ou uma tarefa de agente não congela o desenho do pygame.
"""

from __future__ import annotations

import asyncio
import logging
import queue
import threading
import time
from datetime import datetime, timedelta, timezone
from collections.abc import Callable
from typing import Any
from sqlmodel import Session, select, func, delete

from ..config.settings import Settings
from ..dados.repository import Repository
from ..dados.models import AgentLog
from ..ia.comandos import COMANDOS_IA
from ..ia.director import DirectorService
from ..ia.nsi_comando import e_comando_nsi, interpretar_nsi
from ..ia.client import OllamaClient
from ..ia.provedores.base import NOMES_CURTOS
from .agents import (
    AGENT_DEFINITIONS,
    AGENT_POSITIONS,
    REAL_AGENT_IDS,
    AgentSimulator,
    contar_agentes,
)
from .conversas import ServicoConversas, interpretar_resposta, prompt_conversa
from .events import OfficeEvent
from .messenger import COMANDOS_MSG, MessageError, MessageStore, MessengerService, load_messenger_config
from .nsi_pipeline import PipelineNSI, RunnerPipelineNSI
from .nsi_relatorio import GeradorRelatorioNSI
from .offers import OfferCollector, simulate_candidates
from .pipeline_auto import PipelineAutomatico
from .agents import (
    DEFINICOES_BASE,
    MAX_EQUIPE,
    MIN_EQUIPE,
    NUCLEO,
    POSTOS,
    nome_do_agente,
    postos_livres,
    registrar_agente,
    remover_agente,
    restaurar_equipe_base,
)
from .catalogo_rh import POR_ID, buscar_vaga
from .rh import Decisao, MotorRH
from .squads import MotorSquads, Squad
from .planner import PlannerService
from .reports import ReportService
from .treasury import TreasuryService

COMANDOS_RH = ("rh_status", "rh_contratar", "rh_demitir", "rh_auto")
COMANDOS_SQUAD = ("squad_criar", "squad_listar", "squad_aprovar", "squad_refazer", "squad_parar")
SCHEMA_TEXTO = {
    "type": "object",
    "properties": {"texto": {"type": "string", "minLength": 1, "maxLength": 6000}},
    "required": ["texto"],
    "additionalProperties": False,
}

# Agentes reais (opcionais, dependem de API keys)
try:
    from ..agentes_reais.minerador_real import MineradorReal
    from ..agentes_reais.tendencias_real import TendenciasReal
    from ..agentes_reais.analista_metricas import AnalistaMetricasReal
    REAL_AGENTS_AVAILABLE = True
except ImportError:
    REAL_AGENTS_AVAILABLE = False

logger = logging.getLogger(__name__)



FIM_PROGRESSO = object()  # marcador: a análise NSI acabou, o vigia pode sair


def vigiar_progresso(fila: Any, emitir: Callable[[str, dict[str, Any]], None]) -> None:
    """Traduz os eventos de progresso do pipeline NSI em eventos da UI até receber ``FIM_PROGRESSO``."""

    while True:
        evento = fila.get()
        if evento is FIM_PROGRESSO:
            return
        try:
            emitir("nsi_progresso", {"etapa": evento.etapa, "status": evento.status,
                                     "mensagem": evento.mensagem, "resultado": evento.resultado})
        except Exception:  # um evento perdido não pode matar o vigia nem deixar a fila sem leitor
            logger.exception("Falha ao repassar progresso NSI")

class OfficeOrchestrator:
    def __init__(
        self,
        repository: Repository,
        settings: Settings,
        event_queue: queue.Queue[OfficeEvent],
    ) -> None:
        self.repository = repository
        self.settings = settings
        self.event_queue = event_queue
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._stopping = threading.Event()
        self._command_queue: asyncio.Queue[tuple[str, Any]] | None = None
        self._pending_commands: list[tuple[str, Any]] = []
        self._pending_lock = threading.Lock()
        self._chat_lock = asyncio.Lock()
        self._director: DirectorService | None = None
        self._simulator: AgentSimulator | None = None
        self._minerador_real: MineradorReal | None = None
        self._tendencias_real: TendenciasReal | None = None
        self._analista_metricas_real: AnalistaMetricasReal | None = None
        self._simulation_tasks: list[asyncio.Task[Any]] = []
        # Referências fortes para tasks avulsas (sem isso o GC pode cancelá-las).
        self._background_tasks: set[asyncio.Task[Any]] = set()
        self._ia_status: dict[str, Any] = {}
        self._ultimos_agentes: list[dict[str, Any]] = []
        self._conversas_task: asyncio.Task[Any] | None = None
        self._pipeline: PipelineAutomatico | None = None
        self._pipeline_task: asyncio.Task[Any] | None = None
        self._mensageiro_task: asyncio.Task[Any] | None = None
        self._rh: MotorRH | None = None
        self._rh_task: asyncio.Task[Any] | None = None
        self._squads = MotorSquads()
        self._aguardando_antes = 0
        self._ultima_conversa_ia = -1e9
        self._real_agent_tasks: list[asyncio.Task[Any]] = []
        self._snapshot_task: asyncio.Task[Any] | None = None
        # Pipeline de negócio (Fases 2-6)
        self._treasury: TreasuryService | None = None
        self._collector: OfferCollector | None = None
        self._planner: PlannerService | None = None
        self._reports: ReportService | None = None
        self._messenger: MessengerService | None = None
        self._message_store: MessageStore | None = None
        # Agente NSI (análise de ofertas): pipeline fora da thread da interface.
        self._nsi_runner: RunnerPipelineNSI | None = None
        self._nsi_task: asyncio.Task[Any] | None = None

    def start(self, timeout: float = 8.0) -> bool:
        """Inicia a thread do orquestrador e espera a inicialização local."""

        if self._thread and self._thread.is_alive():
            return True
        self._thread = threading.Thread(target=self._thread_main, name="escritorio-orquestrador", daemon=True)
        self._thread.start()
        return self._ready.wait(timeout=timeout)

    def _thread_main(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            loop.run_until_complete(self._bootstrap())
            self._ready.set()
            loop.run_forever()
        except Exception:
            logger.exception("Falha fatal no orquestrador")
            self._ready.set()
        finally:
            try:
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            except Exception:
                logger.exception("Erro ao encerrar tarefas do orquestrador")
            loop.close()

    async def _bootstrap(self) -> None:
        self.repository.seed_agents(AGENT_DEFINITIONS)
        self._command_queue = asyncio.Queue()
        self._rh = MotorRH(automatico=bool(getattr(self.settings, "rh_automatico", True)),
                           max_equipe=MAX_EQUIPE, min_equipe=MIN_EQUIPE, nucleo=NUCLEO | set(REAL_AGENT_IDS))
        self._restaurar_equipe()
        self._squads.carregar(self.repository.get_state("squads"))
        self._simulator = AgentSimulator(self.repository, self._emit_agent_update)
        self._simulator.demanda = self._rh.demanda
        self._director = DirectorService(self.repository, self.settings)
        health = await self._director.initialize()
        self._emit("health", health.to_dict())
        await self._atualizar_ia_status()
        roteador = getattr(self._director, "_roteador", None)
        if roteador is not None:
            roteador.on_troca(self._ao_trocar_ia)

        # Pipeline de negócio: caixa, ofertas, planejamento, relatórios e mensageiro.
        self._treasury = TreasuryService(self.repository, pocket_cap=self.settings.pocket_cap)
        self._collector = OfferCollector(self.repository)
        self._planner = PlannerService(self.repository)
        self._reports = ReportService(
            self.repository,
            self._treasury,
            self._collector,
            self.settings.reports_dir,
        )
        self._message_store = MessageStore(self.settings.data_dir / "mensagens.json")
        self._messenger = load_messenger_config(self.repository, self._message_store)
        logger.info(
            "Pipeline pronto: %s | mensageiro conectado=%s",
            self._treasury.state().to_dict(),
            self._messenger.status()["connected"],
        )

        # Determinar quais agentes rodam como reais vs simulados
        reais_habilitados = REAL_AGENTS_AVAILABLE and self.settings.agentes_reais_habilitados

        # Agentes simulados: todos por padrão; os que têm versão real só simulam se reais desligados
        simulated_agent_ids = [
            item["id"] for item in AGENT_DEFINITIONS
            if item["id"] in AGENT_POSITIONS and (item["id"] not in REAL_AGENT_IDS or not reais_habilitados)
        ]
        for agent_id in simulated_agent_ids:
            self._simulation_tasks.append(asyncio.create_task(self._simulator.run(agent_id)))

        # Agentes reais (Minerador, Tendências e Analista de Métricas)
        if reais_habilitados:
            self._minerador_real = MineradorReal(self.repository, self._emit_agent_update, self.settings)
            self._tendencias_real = TendenciasReal(self.repository, self._emit_agent_update, self.settings)
            self._analista_metricas_real = AnalistaMetricasReal(self.repository, self._emit_agent_update, self.settings)
            self._real_agent_tasks.append(asyncio.create_task(self._minerador_real.run()))
            self._real_agent_tasks.append(asyncio.create_task(self._tendencias_real.run()))
            self._real_agent_tasks.append(asyncio.create_task(self._analista_metricas_real.run()))
            logger.info("Agentes reais Minerador, Tendências e Analista de Métricas iniciados")
            # Pequeno yield para que run() execute o _update_status inicial antes do primeiro snapshot
            await asyncio.sleep(0)
        elif REAL_AGENTS_AVAILABLE:
            logger.info(
                "Agentes reais disponíveis, mas agentes_reais_habilitados=false: "
                "minerador e tendencias rodam simulados."
            )
        else:
            logger.warning("Agentes reais não disponíveis (import falhou), usando simulação para todos")

        # Limpeza de agent_logs: mantém últimos 30 dias ou 50k linhas
        await self._cleanup_agent_logs()

        # Drenar comandos pendentes e sinalizar ready SOB O MESMO LOCK (evita corrida)
        with self._pending_lock:
            self._drain_pending_commands_locked()
            self._ready.set()

        self._simulation_tasks.append(asyncio.create_task(self._command_loop()))

        # Task periódica de snapshot (a cada 2s)
        self._snapshot_task = asyncio.create_task(self._periodic_snapshot())
        self._servico_conversas = ServicoConversas(self.repository, gerador_ia=self._gerar_conversa_ia)
        self._conversas_task = asyncio.create_task(self._loop_conversas())
        self._rh_task = asyncio.create_task(self._loop_rh())
        if self._collector is not None and self.settings.simulation_enabled:
            self._pipeline = PipelineAutomatico(
                self.repository, self._collector, self.settings, self._emit_pipeline,
                carteira=self._carteira, pausado=self._pipeline_pausado,
            )
            self._pipeline_task = asyncio.create_task(self._pipeline.loop())
        self._mensageiro_task = asyncio.create_task(self._loop_mensageiro())

        self._emit_snapshot()

    def _drain_pending_commands(self) -> None:
        """Transfere _pending_commands para _command_queue na ordem, thread-safe (usa lock interno)."""
        self._drain_pending_commands_locked()

    def _drain_pending_commands_locked(self) -> None:
        """Transfere _pending_commands para _command_queue. DEVE ser chamado com _pending_lock já adquirido."""
        if not self._pending_commands:
            return
        commands = self._pending_commands[:]
        self._pending_commands.clear()
        for command, payload in commands:
            try:
                self._command_queue.put_nowait((command, payload))
            except asyncio.QueueFull:
                logger.warning("Command queue cheia, descartando: %s", command)

    async def _cleanup_agent_logs(self) -> None:
        """Remove logs antigos: mantém últimos 30 dias ou 50.000 linhas, o que for menor."""
        try:
            cutoff = datetime.now(timezone.utc) - timedelta(days=30)
            with Session(self.repository.engine) as session:
                # Conta total
                total = session.exec(select(func.count(AgentLog.id))).one()
                if total <= 50000:
                    # Ainda remove por data se houver muito antigos
                    deleted = session.exec(
                        delete(AgentLog).where(AgentLog.created_at < cutoff)
                    ).rowcount
                    if deleted:
                        logger.info(f"Limpeza agent_logs: {deleted} entradas antigas (>30 dias) removidas")
                else:
                    # Remove os mais antigos até ficar em 50k
                    excess = total - 50000
                    # Pega IDs dos mais antigos
                    stmt = select(AgentLog.id).order_by(AgentLog.created_at.asc()).limit(excess)
                    old_ids = [row[0] for row in session.exec(stmt).all()]
                    if old_ids:
                        session.exec(delete(AgentLog).where(AgentLog.id.in_(old_ids)))
                        logger.info(f"Limpeza agent_logs: {len(old_ids)} entradas excedentes removidas (limite 50k)")
                session.commit()
        except Exception as exc:
            logger.warning(f"Falha na limpeza de agent_logs: {exc}")

    async def _command_loop(self) -> None:
        assert self._command_queue is not None
        while True:
            command, payload = await self._command_queue.get()
            try:
                if command == "chat":
                    await self._handle_chat(str(payload))
                elif command == "nsi":
                    await self._handle_nsi(str(payload))
                elif command == "cancelar_nsi":
                    self.cancelar_nsi()
                elif command == "toggle_agent":
                    self._toggle_agent(str(payload))
                elif command == "snapshot":
                    self._emit_snapshot()
                elif command == "importar":
                    await self._handle_import(str(payload))
                elif command == "coletar_ofertas":
                    self._handle_collect_offers(int(payload) if isinstance(payload, int) else 8)
                elif command == "abrir_teste":
                    self._handle_start_test(str(payload))
                elif command == "gasto_teste":
                    self._handle_test_spend(str(payload))
                elif command == "deposito":
                    self._handle_deposit(str(payload))
                elif command == "receita":
                    self._handle_credit(str(payload))
                elif command == "decisao_teste":
                    self._handle_test_decision(str(payload))
                elif command == "gerar_relatorio":
                    self._handle_generate_report()
                elif command == "plano":
                    self._handle_plan()
                elif command == "enviar_mensagem":
                    await self._handle_send_message(str(payload))
                elif command == "fila_mensagens":
                    await self._handle_flush_messages()
                elif command in COMANDOS_IA:
                    await self._handle_ia(command, payload)
                elif command in COMANDOS_MSG:
                    await self._handle_mensageiro(command, payload)
                elif command in COMANDOS_RH:
                    await self._handle_rh(command, payload)
                elif command in COMANDOS_SQUAD:
                    await self._handle_squad(command, payload)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Erro ao executar comando %s", command)
            finally:
                self._command_queue.task_done()

    async def _periodic_snapshot(self) -> None:
        """Emite snapshot a cada 2 segundos para manter UI atualizada."""
        ciclos = 0
        try:
            while True:
                await asyncio.sleep(2.0)
                ciclos += 1
                # A cada ~30 s, reavalia a saúde da IA pela MESMA fonte do roteador.
                # Assim, se o Ollama abrir ou cair, o painel muda sozinho.
                if ciclos % 15 == 0 and self._director is not None:
                    try:
                        health = await self._director.atualizar_saude()
                        self._emit("health", health.to_dict())
                        await self._atualizar_ia_status()
                    except Exception:
                        logger.exception("Falha ao atualizar saúde da IA")
                if self._running_check():
                    self._emit_snapshot()
        except asyncio.CancelledError:
            pass

    def _running_check(self) -> bool:
        return self._loop is not None and not self._loop.is_closed()

    def _schedule(self, command: str, payload: Any) -> None:
        if self._loop is None or not self._ready.is_set():
            with self._pending_lock:
                self._pending_commands.append((command, payload))
            return
        try:
            self._loop.call_soon_threadsafe(self._enqueue_command, command, payload)
        except RuntimeError:
            with self._pending_lock:
                self._pending_commands.append((command, payload))

    def _enqueue_command(self, command: str, payload: Any) -> None:
        if self._command_queue is not None:
            self._command_queue.put_nowait((command, payload))
        else:
            with self._pending_lock:
                self._pending_commands.append((command, payload))

    def submit_chat(self, text: str) -> None:
        self._schedule("chat", text)

    def toggle_agent(self, agent_id: str) -> None:
        self._schedule("toggle_agent", agent_id)

    def import_metrics(self, path: str) -> None:
        self._schedule("importar", path)

    def request_snapshot(self) -> None:
        self._schedule("snapshot", None)

    def squad(self, comando: str, payload: Any = None) -> None:
        """Squads: /squad <pedido>, /squads, /aprovar, /refazer <o que mudar>, /parar."""
        if comando not in COMANDOS_SQUAD:
            raise ValueError(f"Comando de squad desconhecido: {comando}")
        self._schedule(comando, payload)

    def rh(self, comando: str, payload: Any = None) -> None:
        """RH: /rh (situação), /contratar [área ou cargo], /demitir <nome>, /rh auto|manual."""
        if comando not in COMANDOS_RH:
            raise ValueError(f"Comando de RH desconhecido: {comando}")
        self._schedule(comando, payload)

    def mensageiro(self, comando: str, payload: Any = None) -> None:
        """Assistente de conexão do Telegram/Discord e escolhas do que enviar."""
        if comando not in COMANDOS_MSG:
            raise ValueError(f"Comando do mensageiro desconhecido: {comando}")
        self._schedule(comando, payload)

    def ia(self, comando: str, payload: Any = None) -> None:
        """Comandos de troca de IA (ver ``escritorio.ia.comandos``)."""
        if comando not in COMANDOS_IA:
            raise ValueError(f"Comando de IA desconhecido: {comando}")
        self._schedule(comando, payload)

    # ------------------------------------------------------------- API pública

    def collect_offers(self, count: int = 8) -> None:
        """Executa uma rodada de coleta (simulada quando não há conector)."""

        self._schedule("coletar_ofertas", count)

    def start_test(self, offer_id: str) -> None:
        self._schedule("abrir_teste", offer_id)

    def register_test_spend(self, payload: str) -> None:
        """Payload: ``teste_id|valor|motivo``."""

        self._schedule("gasto_teste", payload)

    def deposit_cash(self, payload: str) -> None:
        """Payload: ``valor|motivo``. Aporte do dono: não vira lucro."""

        self._schedule("deposito", payload)

    def register_credit(self, payload: str) -> None:
        """Payload: ``valor|motivo|a_receber``. Receita confirmada."""

        self._schedule("receita", payload)

    def decide_test(self, payload: str) -> None:
        """Payload: ``teste_id|dia|decisao``."""

        self._schedule("decisao_teste", payload)

    def generate_report(self) -> None:
        self._schedule("gerar_relatorio", None)

    def request_plan(self) -> None:
        self._schedule("plano", None)

    def queue_message(self, text: str, *, channel: str = "LOCAL") -> None:
        self._schedule("enviar_mensagem", f"{channel}|{text}")

    def flush_messages(self) -> None:
        self._schedule("fila_mensagens", None)

    async def _handle_chat(self, text: str) -> None:
        # O comando NSI é determinístico: não passa pelo LLM.
        if e_comando_nsi(text):
            await self._handle_nsi(text)
            return
        if self._director is None:
            return
        self._rh_trabalho(1.0)
        async with self._chat_lock:
            self.repository.update_agent(
                "diretor",
                status="TRABALHANDO",
                current_task="Lendo o pedido do dono",
                last_action="Pedido recebido no chat",
            )
            self._emit_agent_update(
                {"agent_id": "diretor", "status": "TRABALHANDO", "x": 755, "y": 505}
            )
            self._emit("chat_pending", {"text": text})
            try:
                reply = await self._director.respond(text)
                await self._atualizar_ia_status()
                if reply.acao == "IA_INDISPONIVEL":
                    await self._perguntar_troca_manual(text)
                self._emit(
                    "chat_reply",
                    {
                        "text": reply.resposta,
                        "action": reply.acao,
                        "phase": reply.fase,
                        "model": self._director.ultimo_modelo,
                        "provider": self._director.ultimo_provedor,
                        "latency_ms": self._director.ultima_latencia_ms,
                    },
                )
                self.repository.update_agent(
                    "diretor",
                    status="TRABALHANDO",
                    current_task="Aguardando o próximo pedido",
                    last_action="Resposta entregue ao Diretor",
                )
            except Exception as exc:
                logger.exception("Erro no chat do Diretor")
                self._emit("chat_error", {"text": str(exc)})

    def submit_nsi(self, texto: str) -> None:
        """Roda a análise de ofertas do agente NSI."""

        self._schedule("nsi", texto)

    def cancelar_nsi(self) -> None:
        """Cancela a análise NSI em andamento."""

        if self._nsi_runner is not None:
            self._nsi_runner.cancelar()
            self._emit("nsi_cancelado", {"texto": "Cancelamento pedido."})

    async def _handle_nsi(self, texto: str) -> None:
        """Interpreta ``NSI <url> [observações]`` e roda o pipeline.

        O comando NSI não passa pelo Diretor (LLM): ele é determinístico.
        O pipeline roda em thread própria, fora da thread da interface, e cada
        evento de progresso vira um ``OfficeEvent`` na fila da UI.
        """

        parsed = interpretar_nsi(texto)
        if isinstance(parsed, str):
            self._emit("chat_reply", {"text": parsed, "action": "NSI_USO", "phase": 1, "local": True})
            return

        comando, _ = parsed

        if self._nsi_runner is not None and self._nsi_runner.rodando:
            self._emit(
                "chat_reply",
                {
                    "text": "Já existe uma análise NSI rodando. Cancele antes de iniciar outra.",
                    "action": "NSI_OCUPADO",
                    "phase": 1,
                    "local": True,
                },
            )
            return

        self._emit(
            "nsi_iniciado",
            {"url": comando.url, "nivel": comando.nivel, "observacoes": comando.observacoes},
        )

        # O NSI usa o Ollama local (nunca um provedor remoto): o LLM só
        # organiza a leitura dos fatos coletados.
        pipeline = PipelineNSI(
            cliente_llm=OllamaClient(
                self.settings.ollama_url,
                self.settings.ollama_timeout_seconds,
            ),
            modelo_llm="qwen3:4b-instruct",
            pocket_cap=self.settings.pocket_cap,
        )
        self._nsi_runner = RunnerPipelineNSI(pipeline)

        vigia_thread = threading.Thread(target=vigiar_progresso, args=(pipeline.fila, self._emit),
                                        name="nsi-progresso", daemon=True)
        vigia_thread.start()

        def rodar() -> None:
            """Executa o pipeline e grava o relatório (tudo fora da UI)."""

            try:
                self._nsi_runner.iniciar(comando)  # type: ignore[union-attr]
                self._nsi_runner.aguardar()  # type: ignore[union-attr]
                resultado = self._nsi_runner.resultado  # type: ignore[union-attr]
                if resultado is None:
                    raise RuntimeError("O pipeline NSI não devolveu resultado.")

                relatorio = GeradorRelatorioNSI(self.settings.reports_dir).gerar(resultado)
                self._emit(
                    "nsi_relatorio",
                    {
                        "caminho_md": str(relatorio.caminho_md),
                        "caminho_json": str(relatorio.caminho_json),
                        "ok": resultado.ok,
                        "cancelado": resultado.cancelado,
                        "erros": list(resultado.erros),
                        "nota": resultado.veredito.nota if resultado.veredito else None,
                        "classe": resultado.veredito.classe if resultado.veredito else None,
                    },
                )
                self._emit(
                    "chat_reply",
                    {
                        "text": self._texto_nsi(resultado, relatorio),
                        "action": "NSI_RELATORIO",
                        "phase": 1,
                        "local": True,
                    },
                )
            except Exception as exc:
                logger.exception("Falha na análise NSI")
                self._emit(
                    "chat_reply",
                    {"text": f"Falha na análise NSI: {exc}", "action": "NSI_ERRO", "phase": 1, "local": True},
                )
            finally:
                pipeline.fila.put(FIM_PROGRESSO)  # o vigia termina junto com a análise

        self._nsi_task = asyncio.create_task(asyncio.to_thread(rodar))
        self._background_tasks.add(self._nsi_task)
        self._nsi_task.add_done_callback(self._background_tasks.discard)

    def _texto_nsi(self, resultado: Any, relatorio: Any) -> str:
        """Resumo curto do resultado NSI para o chat."""

        if resultado.cancelado:
            return "Análise NSI cancelada."
        if resultado.erros:
            return "Análise NSI terminou com erro: " + "; ".join(resultado.erros[:3])
        partes = [f"Análise NSI concluída. Relatório: {relatorio.caminho_md}"]
        if resultado.veredito:
            partes.append(f"Veredito: {resultado.veredito.classe} (nota {resultado.veredito.nota}/100).")
        if resultado.orcamento and resultado.orcamento.orcamento_bruto.disponivel:
            partes.append(f"Orçamento de teste: R$ {resultado.orcamento.orcamento_bruto.numero:.2f}.")
        return " ".join(partes)

    async def _handle_import(self, filepath: str) -> None:
        """Processa comando /importar chamando o importador de métricas."""
        from pathlib import Path
        from escritorio.metricas.importador import parse_meta_ads_csv, parse_xlsx

        path = Path(filepath.strip())
        if not path.exists():
            self._emit("chat_reply", {"text": f"Arquivo não encontrado: {path}", "action": "IMPORTAR_ERRO", "phase": 1, "local": True})
            return

        try:
            if path.suffix.lower() in (".xlsx", ".xls"):
                from escritorio.metricas.importador import parse_xlsx
                metrics = parse_xlsx(path)
            else:
                from escritorio.metricas.importador import parse_meta_ads_csv
                metrics = parse_meta_ads_csv(path)

            if not metrics:
                self._emit("chat_reply", {"text": "Nenhuma métrica válida encontrada no arquivo.", "action": "IMPORTAR_VAZIO", "phase": 1, "local": True})
                return

            imported, duplicates, errors = self.repository.bulk_upsert_ad_metrics(metrics)

            msg = f"Importação concluída: {imported} importadas, {duplicates} duplicadas ignoradas, {errors} com erro."
            self._emit("chat_reply", {"text": msg, "action": "IMPORTAR_OK", "phase": 1, "local": True})

        except Exception as exc:
            logger.exception("Erro na importação de métricas")
            self._emit("chat_reply", {"text": f"Erro na importação: {exc}", "action": "IMPORTAR_ERRO", "phase": 1, "local": True})

    def _handle_collect_offers(self, count: int = 8) -> None:
        """Coleta ofertas (simuladas) e valida pelo pipeline."""

        if self._collector is None:
            return
        candidates = simulate_candidates(count=count)
        self._rh_trabalho(count * 1.5)
        report = self._collector.collect(candidates, source="SIMULACAO")
        self.repository.add_agent_log(
            "minerador",
            f"Coleta simulada: {report.total} oferta(s), {report.validated} validada(s), "
            f"{report.rejected} rejeitada(s).",
        )
        best = report.best_offer_id
        if report.total:
            texto = f"{report.total} oferta(s) nova(s)"
            if report.best_score is not None:
                texto += f", melhor score {int(report.best_score)}"
            self._emit("entrega", {"de": "minerador", "para": "verificador", "texto": texto})
        self._emit(
            "pipeline_report",
            {
                "total": report.total,
                "validated": report.validated,
                "rejected": report.rejected,
                "best_offer_id": best,
                "best_score": report.best_score,
                "details": report.details,
            },
        )
        self._emit_snapshot()

    def _handle_start_test(self, offer_id: str) -> None:
        if self._treasury is None:
            return
        try:
            progress = self._treasury.start_test(offer_id)
        except Exception as exc:
            self._emit("chat_reply", {"text": f"Não consegui abrir o teste: {exc}", "action": "TESTE_ERRO", "phase": 2, "local": True})
            return
        self._emit(
            "test_update",
            {
                **progress.to_dict(),
                "message": (
                    f"Teste {progress.test_id} aberto para a oferta {offer_id}. "
                    f"Teto de R$ {progress.pocket_cap:.2f} e limite diário de "
                    f"R$ {progress.daily_limit:.2f}."
                ),
            },
        )
        self._emit_snapshot()

    def _handle_test_spend(self, payload: str) -> None:
        if self._treasury is None:
            return
        parts = [item.strip() for item in payload.split("|", 2)]
        if len(parts) < 2:
            self._emit("chat_reply", {"text": "Gasto inválido. Use: teste_id|valor|motivo", "action": "GASTO_ERRO", "phase": 2, "local": True})
            return
        test_id = parts[0]
        try:
            amount = float(parts[1].replace("R$", "").replace(" ", ""))
        except ValueError:
            self._emit("chat_reply", {"text": "Valor inválido para o gasto do teste.", "action": "GASTO_ERRO", "phase": 2, "local": True})
            return
        reason = parts[2] if len(parts) > 2 else "gasto de mídia"
        try:
            progress = self._treasury.register_spend(test_id, amount, reason=reason)
        except Exception as exc:
            self._emit("chat_reply", {"text": f"Gasto bloqueado: {exc}", "action": "GASTO_BLOQUEADO", "phase": 2, "local": True})
            if "limite do bolso" in str(exc):
                self._notificar("gasto_teto", f"Gasto bloqueado no teste {test_id}: {exc}")
            return
        self._emit(
            "test_update",
            {
                **progress.to_dict(),
                "message": (
                    f"Gasto de R$ {amount:.2f} registrado no dia {progress.day}. "
                    f"Restam R$ {progress.remaining:.2f} do teto."
                ),
            },
        )
        self._emit_snapshot()

    def _handle_deposit(self, payload: str) -> None:
        """Aporte do dono. Entra no bolso, não vira lucro do mês."""

        if self._treasury is None:
            return
        parts = [item.strip() for item in payload.split("|", 1)]
        try:
            amount = float(parts[0].replace("R$", "").replace(" ", ""))
        except (IndexError, ValueError):
            self._emit("chat_reply", {"text": "Valor inválido para o depósito.", "action": "DEPOSITO_ERRO", "phase": 2, "local": True})
            return
        reason = parts[1] if len(parts) > 1 else "aporte do dono"
        try:
            state = self._treasury.deposit(amount, reason=reason)
        except Exception as exc:
            self._emit("chat_reply", {"text": f"Depósito bloqueado: {exc}", "action": "DEPOSITO_ERRO", "phase": 2, "local": True})
            return
        self._emit(
            "cash_update",
            {
                **state.to_dict(),
                "message": (
                    f"Aporte de R$ {amount:.2f} registrado. "
                    f"Disponível: R$ {state.available:.2f}. "
                    "Aporte do dono não conta como lucro do mês."
                ),
            },
        )
        self._emit_snapshot()

    def _handle_credit(self, payload: str) -> None:
        """Receita confirmada. Entra como lucro, ou fica a receber."""

        if self._treasury is None:
            return
        parts = [item.strip() for item in payload.split("|", 2)]
        try:
            amount = float(parts[0].replace("R$", "").replace(" ", ""))
        except (IndexError, ValueError):
            self._emit("chat_reply", {"text": "Valor inválido para a receita.", "action": "RECEITA_ERRO", "phase": 2, "local": True})
            return
        reason = parts[1] if len(parts) > 1 else "receita confirmada"
        as_receivable = len(parts) > 2 and parts[2].strip().lower() in {"1", "true", "sim", "receber"}
        try:
            state = self._treasury.credit(amount, reason=reason, as_receivable=as_receivable)
        except Exception as exc:
            self._emit("chat_reply", {"text": f"Receita bloqueada: {exc}", "action": "RECEITA_ERRO", "phase": 2, "local": True})
            return
        destino = "a receber" if as_receivable else "confirmada no bolso"
        self._emit(
            "cash_update",
            {
                **state.to_dict(),
                "message": (
                    f"Receita de R$ {amount:.2f} registrada ({destino}). "
                    f"Lucro do mês: R$ {state.month_profit:.2f}."
                ),
            },
        )
        self._emit_snapshot()

    def _handle_test_decision(self, payload: str) -> None:
        if self._treasury is None:
            return
        parts = [item.strip() for item in payload.split("|", 2)]
        if len(parts) < 3:
            self._emit("chat_reply", {"text": "Decisão inválida. Use: teste_id|dia|decisao", "action": "DECISAO_ERRO", "phase": 2, "local": True})
            return
        test_id = parts[0]
        try:
            day = int(parts[1])
        except ValueError:
            self._emit("chat_reply", {"text": "Dia inválido na decisão.", "action": "DECISAO_ERRO", "phase": 2, "local": True})
            return
        decision = parts[2]
        try:
            progress = self._treasury.decide(test_id, day, decision)
        except Exception as exc:
            self._emit("chat_reply", {"text": f"Decisão não registrada: {exc}", "action": "DECISAO_ERRO", "phase": 2, "local": True})
            return
        self._emit(
            "test_update",
            {
                **progress.to_dict(),
                "message": f"Decisão do dia {day} registrada: {decision.upper()}. Status: {progress.status}.",
            },
        )
        self._emit_snapshot()

    def _handle_generate_report(self) -> None:
        if self._reports is None:
            return
        report = self._reports.build_daily()
        paths = self._reports.save(report, basename="relatorio-diario")
        self.repository.add_agent_log(
            "arquivista",
            f"Relatório diário gravado em {paths['html'].name}.",
        )
        self._emit(
            "report_ready",
            {
                "html": str(paths["html"]),
                "markdown": str(paths["markdown"]),
                "json": str(paths["json"]),
                "message": f"Relatório diário gravado: {paths['html'].name}",
            },
        )

    def _handle_plan(self) -> None:
        if self._planner is None or self._treasury is None:
            return
        state = self._treasury.state()
        active = self._treasury.active_test()
        plan = self._planner.build_plan(
            offers_found_today=self.repository.count_ads_today(),
            validated_offers=self.repository.count_validated_offers(),
            active_test=active is not None,
            pocket_free=state.pocket_free,
            monthly_goal=self.settings.monthly_goal,
            month_profit=state.month_profit,
        )
        self._planner.persist(plan)
        self._emit(
            "plan_ready",
            {
                **plan.to_dict(),
                "message": f"Plano do dia com {plan.task_count} tarefa(s).",
            },
        )
        self._emit_snapshot()

    async def _handle_send_message(self, payload: str) -> None:
        if self._messenger is None:
            return
        channel, _, content = payload.partition("|")
        try:
            message = self._messenger.queue(content, channel=channel or "LOCAL")
        except Exception as exc:
            self._emit("chat_reply", {"text": f"Mensagem não enfileirada: {exc}", "action": "MENSAGEM_ERRO", "phase": 3, "local": True})
            return
        self._emit(
            "message_queued",
            {
                **message.to_dict(),
                "message": (
                    f"Mensagem {message.id} enfileirada em {message.channel}. "
                    "Ela só sai quando você pedir o envio."
                ),
            },
        )

    async def _handle_flush_messages(self) -> None:
        if self._messenger is None:
            return
        result = await self._messenger.flush()
        self._emit("message_flush", {**result, "message": f"Fila processada: {result['sent']} enviada(s), {result['failed']} falha(s)."})

    def _toggle_agent(self, agent_id: str) -> None:
        real_agent = {
            "minerador": self._minerador_real,
            "tendencias": self._tendencias_real,
            "analista_metricas": self._analista_metricas_real,
        }.get(agent_id)
        if real_agent is not None:
            real_agent.toggle_pause()
            self._emit_agent_update(real_agent.get_status())
            self._emit_snapshot()
            return

        # Agentes simulados
        if self._simulator is None:
            return
        runtime = self._simulator.toggle(agent_id)
        if runtime is None:
            return
        self.repository.update_agent(
            agent_id,
            paused=runtime.paused,
            status=runtime.status,
            current_task="Pausado pelo Diretor" if runtime.paused else "Retomado pelo Diretor",
            last_action="Pausado pelo Diretor" if runtime.paused else "Retomado pelo Diretor",
        )
        self.repository.add_agent_log(
            agent_id,
            "Pausado pelo Diretor" if runtime.paused else "Retomado pelo Diretor",
        )
        self._emit_agent_update(
            {
                "agent_id": agent_id,
                "status": runtime.status,
                "x": runtime.x,
                "y": runtime.y,
                "target_x": runtime.target_x,
                "target_y": runtime.target_y,
                "paused": runtime.paused,
            }
        )
        self._emit_snapshot()

    def _emit_agent_update(self, payload: dict[str, Any]) -> None:
        self._emit("agent_update", payload)

    def _emit(self, event_type: str, data: dict[str, Any]) -> None:
        """Emite evento na fila (suporta queue.Queue síncrono e asyncio.Queue assíncrono)."""
        event = OfficeEvent(event_type, data)
        try:
            # Tenta put síncrono (queue.Queue)
            self.event_queue.put_nowait(event)
        except (AttributeError, asyncio.QueueFull):
            # Se não tem put_nowait ou queue cheia, tenta put assíncrono
            try:
                task = asyncio.create_task(self.event_queue.put(event))
            except RuntimeError:
                logger.debug("Evento %s descartado: sem event loop", event_type)
            else:
                self._background_tasks.add(task)
                task.add_done_callback(self._background_tasks.discard)

    def _emit_snapshot(self) -> None:
        if self._simulator is None:
            return
        records = {item.id: item for item in self.repository.list_agents()}
        agents: list[dict[str, Any]] = []

        # IDs dos agentes reais ativos (para pular suas versões simuladas)
        real_agent_ids = set()
        if self._minerador_real:
            real_agent_ids.add("minerador")
        if self._tendencias_real:
            real_agent_ids.add("tendencias")
        if self._analista_metricas_real:
            real_agent_ids.add("analista_metricas")

        # Agentes simulados (pula os que têm agente real ativo)
        for runtime_snapshot in self._simulator.all_snapshots():
            agent_id = runtime_snapshot["agent_id"]
            if agent_id in real_agent_ids:
                continue  # versão real será adicionada abaixo
            record = records.get(agent_id)
            agents.append(
                {
                    "id": agent_id,
                    "name": record.name if record else agent_id,
                    "role": record.role if record else "Agente",
                    "status": runtime_snapshot["status"],
                    "current_task": record.current_task if record else "",
                    "last_action": record.last_action if record else "",
                    "paused": runtime_snapshot.get("paused", False),
                    "x": runtime_snapshot["x"],
                    "y": runtime_snapshot["y"],
                }
            )

        # Agentes reais (posições fixas no escritório)
        for real_agent in (self._minerador_real, self._tendencias_real, self._analista_metricas_real):
            if real_agent:
                status_data = real_agent.get_status()
                agent_id = status_data["agent_id"]
                base_x, base_y = AGENT_POSITIONS[agent_id]  # todo agente real precisa de posto
                record = records.get(agent_id)
                agents.append(
                    {
                        "id": agent_id,
                        "name": record.name if record else agent_id,
                        "role": record.role if record else "Agente Real",
                        "status": status_data["status"],
                        "current_task": status_data["current_task"],
                        "last_action": status_data["last_action"],
                        "paused": status_data["paused"],
                        "x": float(base_x),
                        "y": float(base_y),
                    }
                )

        self._ultimos_agentes = agents
        cash = self.repository.financial_snapshot()
        test = self.repository.active_test()
        health = self._director.health if self._director else None
        state = (
            "OPERATIVO"
            if health and health.online and health.selected_model
            else "IA DESLIGADA"
        )
        self._emit(
            "snapshot",
            {
                "agents": agents,
                "counters": {
                    **self._contar_e_avisar(agents),
                    "offers_found_today": self.repository.count_ads_today(),
                    "validated_offers": self.repository.count_validated_offers(),
                    "month_profit": cash.month_profit,
                },
                "cash": {
                    "pocket": cash.pocket,
                    "receivable": cash.receivable,
                    "available": cash.available,
                },
                "test": None
                if test is None
                else {
                    "id": test.id,
                    "day": test.day,
                    "total_days": test.total_days,
                    "spent": test.spent,
                    "pocket_cap": test.pocket_cap,
                    "status": test.status,
                },
                "state": state,
                "simulation": self.settings.simulation_enabled,
                "health": health.to_dict() if health else {},
                "ia": self._ia_status,
                "contador": self._pipeline.contador() if self._pipeline is not None else None,
                "funil": self._resumo_funil_seguro(),
                "data_sources": {
                    "meta": bool(self.settings.meta_access_token),
                    "hotmart_api": bool(self.settings.hotmart_client_id and self.settings.hotmart_client_secret),
                    "serpapi": bool(self.settings.serpapi_key),
                    "public": bool(self.settings.coletores_publicos_habilitados),
                },
                "monthly_goal": self.settings.monthly_goal,
                "pipeline": self._pipeline_snapshot(),
                "messenger": self._messenger.status() if self._messenger else {},
                "plan": self._planner.current_plan() if self._planner else None,
                "rh": self._rh.resumo(len(agents), len(postos_livres())) if self._rh else None,
                "squads": self._squads.resumo(nome_do_agente),
            },
        )

    async def _loop_conversas(self) -> None:
        """A cada 20–35 s tenta puxar uma conversa de corredor sobre o trabalho real."""
        import random

        rng = random.Random()
        try:
            while True:
                await asyncio.sleep(rng.uniform(20, 35))
                try:
                    ofertas = self._collector.list_offers(limit=10) if self._collector else []
                    evento = await self._servico_conversas.proxima(self._ultimos_agentes, ofertas)
                    if evento:
                        self._emit("conversa", evento)
                except Exception:
                    logger.exception("Falha ao montar conversa de corredor")
        except asyncio.CancelledError:
            pass

    async def _gerar_conversa_ia(self, a: str, b: str, ctx: Any) -> list[tuple[str, str]] | None:
        """Falas pelo Ollama (só local, tarefa conversa_ambiente). No máximo 1 a cada 3 min,
        para não disputar o processador com o chat do Diretor."""
        import json
        import time as _time

        if self._director is None or getattr(self._director, "_roteador", None) is None:
            return None
        agora = _time.monotonic()
        if agora - self._ultima_conversa_ia < 180:
            return None
        carteira = self._director._roteador.carteira
        info = await carteira.obter_estado_provedor("ollama")
        if info is None or carteira._motivo_indisponivel(info) is not None:
            return None
        self._ultima_conversa_ia = agora
        provedor = self._director._roteador.provedores["ollama"]
        resposta = await provedor.responder(
            [{"role": "user", "content": prompt_conversa(a, b, ctx)}],
            sistema="Você escreve diálogos curtos e realistas. Responda só em JSON.",
            max_tokens=300,
            timeout=25,
            json_schema={
                "type": "object",
                "properties": {
                    "resposta": {"type": "string", "minLength": 1, "maxLength": 600},
                    "acao": {"type": "string", "maxLength": 40},
                    "fase": {"type": "integer", "minimum": 1, "maximum": 6},
                },
                "required": ["resposta", "acao", "fase"],
                "additionalProperties": False,
            },
        )
        dados = json.loads(resposta.texto)
        return interpretar_resposta(str(dados.get("resposta", "")), a, b) or None

    def _resumo_funil_seguro(self) -> dict[str, Any] | None:
        try:
            return self.repository.resumo_funil(dias=7)
        except Exception:
            logger.exception("Falha ao resumir o funil")
            return None

    # ------------------------------------------------------------- troca de IA

    def _emit_pipeline(self, tipo: str, dados: dict[str, Any]) -> None:
        """Eventos do pipeline + snapshot na hora (a linha do tempo não fica 2 s atrasada)."""
        self._emit(tipo, dados)
        if tipo == "oferta_pronta":
            self._rh_trabalho(5.0)  # cada rodada analisa vários candidatos
            nome = str(dados.get("nome", "")).replace("[SIMULADO]", "").strip()
            simulada = dados.get("simulada", True)
            fonte = dados.get("fonte", "")
            texto = f"Oferta validada: {nome} · score {dados.get('score')}"
            if simulada:
                texto += " (SIMULADA)"
            else:
                texto += f" (REAL · {fonte})" if fonte else " (REAL)"
            if dados.get("veredito"):
                texto += f"\nVerificador: {dados['veredito']}"
            self._notificar("oferta_validada", texto)
            self._emit_snapshot()

    # ------------------------------------------------------------- squads

    def _salvar_squads(self) -> None:
        self.repository.set_state("squads", self._squads.to_state())

    def _separar_id(self, payload: Any) -> tuple[Squad | None, str]:
        """'abc123 texto' -> (squad abc123, 'texto'); sem id válido -> (squad esperando você, texto)."""
        texto = str(payload or "").strip()
        primeiro, _, resto = texto.partition(" ")
        if primeiro and primeiro in self._squads.squads:
            return self._squads.squads[primeiro], resto.strip()
        return self._squads.achar(None), texto

    def _melhor_oferta(self) -> dict[str, Any] | None:
        ofertas = list((self._pipeline_snapshot() or {}).get("offers") or [])
        if not ofertas:
            return None
        reais = [o for o in ofertas if str(o.get("platform", "")).upper() != "SIMULACAO"]
        melhor = dict(max(reais or ofertas, key=lambda o: o.get("score") or 0))
        melhor["simulada"] = not reais
        return melhor

    async def _executor_squad(self, sistema: str, prompt: str) -> str | None:
        """Texto livre pela IA escolhida no painel (com fallback). None = sem IA agora."""
        import json

        carteira = self._carteira()
        if carteira is None:
            return None
        try:
            resposta = await carteira.escolher_e_executar(
                [{"role": "user", "content": prompt}], sistema=sistema + " Responda em JSON: {\"texto\": \"...\"}.",
                max_tokens=1200, json_schema=SCHEMA_TEXTO, timeout=150, tarefa="squad",
            )
            dados = json.loads(resposta.texto)
            return str(dados.get("texto", "")).strip() or None
        except Exception:
            logger.exception("Squad: a IA não respondeu")
            return None

    def _ocupar(self, aid: str, tarefa: str | None) -> None:
        """Mostra no escritório quem está fazendo a etapa (fica TRABALHANDO até terminar)."""
        sim = self._simulator
        if sim is None or aid not in sim.runtimes:
            return
        if tarefa is None:
            sim.tarefa_fixa.pop(aid, None)
            return
        sim.tarefa_fixa[aid] = tarefa
        runtime = sim.runtimes[aid]
        runtime.status = "TRABALHANDO"
        self.repository.update_agent(aid, status="TRABALHANDO", current_task=tarefa, last_action=tarefa)

    async def _rodar_squad(self, sid: str) -> None:
        from .pipeline_auto import numeros_permitidos

        squad = self._squads.squads.get(sid)
        if squad is None:
            return
        oferta = self._melhor_oferta()
        permitidos = numeros_permitidos(oferta) if oferta else {"100"}

        def iniciar(etapa: Any) -> None:
            self._ocupar(etapa.agente, f"Squad {squad.nome}: {etapa.titulo}")
            self._emit_snapshot()

        def terminar(etapa: Any) -> None:
            self._ocupar(etapa.agente, None)
            proxima = next((e for e in squad.etapas[squad.indice + 1:] if e.tipo == "trabalho"), None)
            destino = proxima.agente if proxima else "diretor"
            if destino and destino != etapa.agente:
                self._emit("entrega", {"de": etapa.agente, "para": destino, "texto": f"{etapa.titulo}: feito"})

        await self._squads.avancar(squad, self._executor_squad, oferta, permitidos, iniciar, terminar)
        self._gravar_relatorio_squad(squad)
        self._salvar_squads()
        if squad.estado == "aguardando_aprovacao":
            texto = f"Squad \"{squad.nome}\" precisa de você: {squad.pergunta()}. Abra Squads para ver e aprovar."
            self._emit("aviso", {"texto": texto, "tom": "warn"})
            self._notificar("precisa_de_voce", texto)
        elif squad.estado == "concluido":
            self._emit("aviso", {"texto": f"Squad \"{squad.nome}\" concluído. Resultado em {squad.arquivo}", "tom": "ok"})
        elif squad.estado == "erro":
            self._emit("aviso", {"texto": f"Squad \"{squad.nome}\": {squad.motivo}", "tom": "error"})
        self._emit_snapshot()

    def _gravar_relatorio_squad(self, squad: Squad) -> None:
        try:
            pasta = self.settings.reports_dir / "squads"
            pasta.mkdir(parents=True, exist_ok=True)
            arquivo = pasta / f"squad_{squad.id}.md"
            arquivo.write_text(self._squads.relatorio_md(squad, nome_do_agente), encoding="utf-8")
            squad.arquivo = str(arquivo)
        except OSError:
            logger.exception("Não consegui gravar o relatório do squad")

    def _disparar_squad(self, sid: str) -> None:
        task = asyncio.create_task(self._rodar_squad(sid))
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

    async def _handle_squad(self, comando: str, payload: Any) -> None:
        tom = "info"
        if comando == "squad_criar":
            squad = self._squads.criar(str(payload or ""), list(AGENT_POSITIONS))
            self._rh_trabalho(3.0)
            self._salvar_squads()
            texto = (f"O Arquiteto montou o squad \"{squad.nome}\" com {len(squad.etapas)} etapas. "
                     "Revise o desenho em Squads e aprove para começar.")
            tom = "warn"
            self._notificar("precisa_de_voce", texto)
        elif comando == "squad_listar":
            r = self._squads.resumo(nome_do_agente)["lista"]
            texto = ("Nenhum squad ainda. Use /squad <o que você quer>." if not r else
                     " · ".join(f"{s['id']} {s['nome']} ({s['estado'].replace('_', ' ')})" for s in r[:5]))
        else:
            squad, resto = self._separar_id(payload)
            if squad is None:
                texto, tom = "Nenhum squad para isso. Crie um com /squad <o que você quer>.", "warn"
            elif comando == "squad_aprovar":
                if self._squads.aprovar(squad, resto):
                    texto, tom = f"Squad \"{squad.nome}\" seguindo para a próxima etapa.", "ok"
                    self._disparar_squad(squad.id)
                else:
                    texto, tom = f"O squad \"{squad.nome}\" não está esperando aprovação agora.", "warn"
            elif comando == "squad_refazer":
                if self._squads.refazer(squad, resto):
                    texto, tom = f"Refazendo a etapa com o seu comentário: {resto}", "ok"
                    self._disparar_squad(squad.id)
                else:
                    texto, tom = "Só dá para refazer quando o squad para num checkpoint.", "warn"
            else:  # parar
                self._squads.parar(squad)
                texto, tom = f"Squad \"{squad.nome}\" parado.", "warn"
            self._salvar_squads()
        self._emit("aviso", {"texto": texto, "tom": tom})
        self._emit_snapshot()

    # ------------------------------------------------------------- RH

    def _rh_trabalho(self, quantidade: float) -> None:
        if self._rh is not None:
            self._rh.adicionar_trabalho(quantidade)

    def _restaurar_equipe(self) -> None:
        """Reaplica contratações e saídas salvas (a equipe sobrevive a fechar o app)."""
        estado = self.repository.get_state("rh_equipe")
        if not estado or self._rh is None:
            return
        if not isinstance(estado, dict):
            logger.warning("Estado do RH ilegível; mantendo a equipe original")
            return
        for aid in estado.get("desligados", []):
            if aid in AGENT_POSITIONS and aid not in NUCLEO and aid not in REAL_AGENT_IDS:
                remover_agente(aid)
        for item in estado.get("contratados", []):
            vaga = POR_ID.get(str(item.get("vaga", "")))
            livres = postos_livres()
            if vaga is None or not livres or item.get("id") in AGENT_POSITIONS:
                continue
            posto = item.get("posto") if item.get("posto") in livres else livres[0]
            definicao = {"id": str(item["id"]), "name": vaga.nome, "role": vaga.cargo}
            registrar_agente(definicao, posto, list(vaga.tarefas))
            self.repository.seed_agents([definicao])
            self._rh.entrou(definicao["id"], vaga.id)

    def _salvar_equipe(self) -> None:
        if self._rh is None:
            return
        por_posicao = {pos: pid for pid, pos in POSTOS.items()}
        contratados = [
            {"id": aid, "vaga": vid, "posto": por_posicao.get(AGENT_POSITIONS[aid])}
            for aid, vid in self._rh.vagas_por_agente.items() if aid in AGENT_POSITIONS
        ]
        desligados = [d["id"] for d in DEFINICOES_BASE if d["id"] not in AGENT_POSITIONS]
        self.repository.set_state("rh_equipe", {"contratados": contratados, "desligados": desligados})

    async def _loop_rh(self) -> None:
        """A cada 5 s o RH observa a equipe e, se for o caso, contrata, demite ou registra uma discussão."""
        ultimo = time.monotonic()
        try:
            while True:
                await asyncio.sleep(5.0)
                if self._rh is None:
                    continue
                agora = time.monotonic()
                try:
                    agentes = list(self._ultimos_agentes)
                    self._rh.observar(agentes, agora - ultimo)
                    for decisao in self._rh.decidir(agentes, len(postos_livres())):
                        self._aplicar_rh(decisao)
                except Exception:
                    logger.exception("Falha no ciclo do RH")
                ultimo = agora
        except asyncio.CancelledError:
            pass

    def _aplicar_rh(self, d: Decisao) -> str:
        """Executa uma decisão do RH e devolve o texto para o dono."""
        assert self._rh is not None
        if d.tipo == "contratacao" and d.vaga is not None:
            livres = postos_livres()
            if not livres:
                return "Não há mesa livre para contratar."
            aid, n = d.vaga.id, 2
            while aid in AGENT_POSITIONS:
                aid, n = f"{d.vaga.id}_{n}", n + 1
            definicao = {"id": aid, "name": d.vaga.nome, "role": d.vaga.cargo}
            registrar_agente(definicao, livres[0], list(d.vaga.tarefas))
            self.repository.seed_agents([definicao])
            if self._simulator is not None:
                self._simulator.adicionar(aid)
                self._simulation_tasks.append(asyncio.create_task(self._simulator.run(aid)))
            self._rh.entrou(aid, d.vaga.id)
            texto = f"Contratado: {d.vaga.nome} ({d.vaga.cargo}). Motivo: {d.motivo}."
            self.repository.add_agent_log(aid, f"Contratado pelo RH ({d.motivo}). Perfil: agency-agents/{d.vaga.origem}")
            self._rh.registrar("contratacao", texto, aid)
            self._emit("rh", {"tipo": "contratacao", "texto": texto, "agente": aid, "tom": "ok"})
            self._salvar_equipe()
            self._emit_snapshot()
            return texto
        if d.tipo == "demissao":
            nome = nome_do_agente(d.agente)
            textos = {
                "esgotamento": f"{nome} pediu demissão: esgotado de tanto trabalho.",
                "sem trabalho": f"{nome} pediu demissão: ficou sem trabalho.",
                "manual": f"{nome} foi desligado pelo Diretor.",
            }
            texto = textos.get(d.motivo, f"{nome} saiu da equipe ({d.motivo}).")
            self.repository.add_agent_log(d.agente, texto)
            remover_agente(d.agente)
            if self._simulator is not None:
                self._simulator.remover(d.agente)
            self._rh.saiu(d.agente)
            self._rh.registrar("demissao", texto, d.agente)
            self._emit("rh", {"tipo": "demissao", "texto": texto, "agente": d.agente, "tom": "warn"})
            self._salvar_equipe()
            self._emit_snapshot()
            return texto
        if d.tipo == "discussao":
            na, nb = nome_do_agente(d.agente), nome_do_agente(d.outro)
            tipo = "briga" if d.briga else "discussao"
            texto = f"{na} e {nb} {'brigaram' if d.briga else 'discutiram'} no escritório."
            self._emit("conversa", {
                "a": d.agente, "b": d.outro, "tom": tipo,
                "falas": [{"quem": q, "texto": t} for q, t in d.falas],
                "resumo": f"{na} × {nb}: {d.falas[0][1]}" if d.falas else texto,
            })
            self._rh.registrar(tipo, texto, d.agente)
            self._emit("rh", {"tipo": tipo, "texto": texto, "agente": d.agente,
                              "tom": "error" if d.briga else "info"})
            return texto
        return ""

    async def _handle_rh(self, comando: str, payload: Any) -> None:
        if self._rh is None:
            return
        presentes = [a for a in AGENT_POSITIONS]
        if comando == "rh_status":
            r = self._rh.resumo(len(presentes), len(postos_livres()))
            modo = "automático" if r["automatico"] else "manual"
            texto = (f"Equipe {r['equipe']}/{r['max']} · {r['mesas_livres']} mesa(s) livre(s) · "
                     f"fila {r['minutos_de_fila']} min de trabalho · clima {r['clima']} · RH {modo}.")
            tom = "info"
        elif comando == "rh_auto":
            self._rh.automatico = bool(payload)
            texto = ("RH automático ligado: contrata e aceita demissões sozinho." if payload
                     else "RH manual: só contrata ou demite quando você mandar.")
            tom = "ok"
        elif comando == "rh_contratar":
            vaga = buscar_vaga(str(payload or "")) if payload else self._rh._vaga_em_falta(presentes)
            if vaga is None:
                texto, tom = "Não achei essa vaga. Exemplos: /contratar midia, /contratar tiktok, /contratar preço.", "warn"
            elif not postos_livres():
                texto, tom = "Não há mesa livre. Demita alguém ou espere uma saída.", "warn"
            else:
                texto, tom = self._aplicar_rh(Decisao("contratacao", vaga=vaga, motivo="pedido do Diretor")), "ok"
        elif comando == "rh_demitir":
            alvo = str(payload or "").strip().lower()
            aid = next((a for a in presentes if alvo in (a.lower(), nome_do_agente(a).lower())), None)
            if aid is None:
                texto, tom = f"Não achei '{payload}' na equipe.", "warn"
            elif aid in NUCLEO or aid in REAL_AGENT_IDS:
                texto, tom = f"{nome_do_agente(aid)} é do núcleo do escritório e não pode sair.", "warn"
            elif len(presentes) <= MIN_EQUIPE:
                texto, tom = f"A equipe já está no mínimo ({MIN_EQUIPE}).", "warn"
            else:
                texto, tom = self._aplicar_rh(Decisao("demissao", aid, motivo="manual")), "warn"
        else:
            return
        self._emit("aviso", {"texto": texto, "tom": tom})
        self._emit_snapshot()

    # ------------------------------------------------------------- mensageiro

    def _notificar(self, tipo: str, texto: str) -> None:
        if self._messenger is None:
            return
        try:
            if self._messenger.notificar(tipo, texto):
                self._acordar_mensageiro()
        except Exception:
            logger.exception("Falha ao notificar (%s)", tipo)

    def _acordar_mensageiro(self) -> None:
        evento = getattr(self, "_mensageiro_acordar", None)
        if evento is not None:
            evento.set()

    def _contar_e_avisar(self, agents: list[dict[str, Any]]) -> dict[str, int]:
        """Contagem de agentes; quando alguém passa a esperar aprovação, avisa (se marcado)."""
        contagem = contar_agentes(agents)
        aguardando = contagem["waiting_agents"]
        if aguardando and not self._aguardando_antes:
            self._notificar("precisa_de_voce", f"{aguardando} agente(s) aguardando sua aprovação no escritório.")
        self._aguardando_antes = aguardando
        return contagem

    def _texto_resumo_diario(self) -> str:
        partes = ["Resumo do dia — Escritório de Ofertas"]
        ofertas = self._collector.list_offers(limit=200) if self._collector else []
        hoje = datetime.now(timezone.utc).date()
        de_hoje = [o for o in ofertas if o.found_at and o.found_at.date() == hoje]
        partes.append(f"Ofertas analisadas hoje: {len(de_hoje)}")
        if ofertas:
            melhor = ofertas[0]
            simulada = " (SIMULADA)" if (melhor.platform or "").upper() == "SIMULACAO" else ""
            nome = melhor.name.replace("[SIMULADO]", "").strip()
            partes.append(f"Melhor oferta: {nome} · score {melhor.score}{simulada}")
        if self._treasury is not None:
            partes.append(f"Caixa disponível: R$ {self._treasury.state().available:.2f}".replace(".", ","))
        return "\n".join(partes)

    def _talvez_resumo_diario(self, agora: datetime | None = None) -> None:
        if self._messenger is None:
            return
        prefs = self._messenger.prefs()
        if not prefs["tipos"].get("resumo_diario"):
            return
        agora = agora or datetime.now()
        if agora.strftime("%H:%M") < prefs["hora_resumo"]:
            return
        dia = agora.strftime("%Y-%m-%d")
        if self.repository.get_state("messenger_resumo_dia") == dia:
            return
        if self._messenger.notificar("resumo_diario", self._texto_resumo_diario()):
            self.repository.set_state("messenger_resumo_dia", dia)

    async def _loop_mensageiro(self) -> None:
        """Envia a fila sozinho (só o que o dono marcou entra nela) e cuida do resumo diário."""
        self._mensageiro_acordar = asyncio.Event()
        try:
            while True:
                try:
                    await asyncio.wait_for(self._mensageiro_acordar.wait(), timeout=5.0)
                except TimeoutError:
                    pass
                self._mensageiro_acordar.clear()
                if self._messenger is None:
                    continue
                try:
                    self._talvez_resumo_diario()
                    if self._messenger.status()["connected"] and self._messenger.store.pending():
                        resultado = await self._messenger.flush()
                        if resultado["sent"] or resultado["failed"] or resultado.get("retry"):
                            self._emit_snapshot()
                except Exception:
                    logger.exception("Falha no envio automático da fila")
        except asyncio.CancelledError:
            pass

    async def _handle_mensageiro(self, comando: str, payload: Any) -> None:
        if self._messenger is None:
            return
        m = self._messenger
        try:
            if comando == "msg_detectar":
                chats = await m.detectar_chats()
                if chats:
                    texto, tom = f"{len(chats)} chat(s) encontrado(s). Escolha o seu na lista.", "ok"
                else:
                    texto, tom = "Nenhum chat ainda. Mande qualquer mensagem para o seu bot e tente de novo.", "warn"
            elif comando == "msg_escolher_chat":
                m.escolher_chat(str(payload))
                texto, tom = "Chat salvo. Agora clique em Enviar teste.", "ok"
            elif comando == "msg_teste":
                texto, tom = await m.enviar_teste(str(payload)), "ok"
            elif comando == "msg_tipo":
                dados = payload if isinstance(payload, dict) else {}
                m.marcar_tipo(str(dados.get("tipo")), bool(dados.get("marcado")))
                texto, tom = "", "ok"
            elif comando == "msg_hora":
                m.definir_hora_resumo(str(payload))
                texto, tom = f"Resumo diário às {payload}.", "ok"
            elif comando == "msg_retentar":
                n = m.retry_failed()
                texto, tom = f"{n} mensagem(ns) voltaram para a fila.", "ok"
                self._acordar_mensageiro()
            else:
                return
        except MessageError as exc:
            texto, tom = f"Não deu certo: {exc}", "error"
        if texto:
            self._emit("aviso", {"texto": texto, "tom": tom})
        self._emit_snapshot()

    def _pipeline_pausado(self) -> bool:
        """O pipeline para quando o Minerador é pausado (ele é quem abre cada rodada)."""
        if self._minerador_real is not None:
            return bool(self._minerador_real.runtime.paused)
        if self._simulator is not None:
            runtime = self._simulator.runtimes.get("minerador")
            return bool(runtime.paused) if runtime is not None else False
        return False

    def _carteira(self) -> Any:
        roteador = getattr(self._director, "_roteador", None) if self._director else None
        return roteador.carteira if roteador is not None else None

    def _ao_trocar_ia(self, de: str, para: str | None, motivo: str, texto: str) -> None:
        """Callback da carteira: a troca vira aviso na tela (nunca é silenciosa)."""
        self._emit("ia_troca", {"de": de, "para": para, "motivo": motivo, "texto": texto})
        self._notificar("troca_ia", texto)

    async def _perguntar_troca_manual(self, texto_pedido: str) -> None:
        """Modo manual sem rede de segurança: o fixado falhou. Pergunta antes de trocar."""
        carteira = self._carteira()
        if carteira is None or carteira.modo != "manual" or not carteira.fixado:
            return
        if self.settings.manual_com_rede_de_seguranca:
            return  # nesse caso a carteira já tentou os outros sozinha
        para = await carteira.alternativa_disponivel(excluir=carteira.fixado)
        if para is None:
            return  # não há para onde trocar; a mensagem de erro já explica o motivo
        de = carteira.fixado
        motivo = carteira.ultimos_motivos.get(de, "não respondeu")
        self._emit("ia_pergunta_troca", {
            "de": de, "para": para, "motivo": motivo, "texto": texto_pedido,
            "pergunta": f"{NOMES_CURTOS.get(de, de)} não respondeu ({motivo}). "
                        f"Trocar para {NOMES_CURTOS.get(para, para)} e repetir o pedido?",
        })

    async def _handle_ia(self, comando: str, payload: Any) -> None:
        carteira = self._carteira()
        if carteira is None:
            self._emit("ia_aviso", {"texto": "A IA ainda está iniciando. Tente de novo em alguns segundos.",
                                    "tom": "warn"})
            return
        dados = payload if isinstance(payload, dict) else {}
        nome = NOMES_CURTOS.get
        repetir: str | None = None
        try:
            if comando == "ia_modo":
                await carteira.definir_modo(str(payload))
                texto = ("Modo automático: uso o primeiro provedor disponível da fila."
                         if payload == "automatico" else "Modo manual.")
            elif comando == "ia_fixar":
                pid = str(payload)
                await carteira.fixar_provedor(pid)
                texto = f"Agora uso só {nome(pid, pid)} (modo manual)."
            elif comando == "ia_ordem":
                await carteira.reordenar_fila([str(p) for p in payload or []])
                texto = "Nova ordem: " + " → ".join(nome(p, p) for p in carteira.ordem)
            elif comando == "ia_habilitar":
                pid, ligado = str(dados.get("provedor")), bool(dados.get("habilitado"))
                await carteira.habilitar_provedor(pid, ligado)
                texto = f"{nome(pid, pid)} {'ligado' if ligado else 'desligado'}."
            elif comando == "ia_saldo_manual":
                pid = str(dados.get("provedor"))
                await carteira.atualizar_saldo_manual(pid, float(dados.get("saldo", 0)))
                texto = f"Saldo do {nome(pid, pid)} corrigido para {float(dados.get('saldo', 0)):g}."
            elif comando == "ia_limiar":
                pid = str(dados.get("provedor"))
                valor, tipo = float(dados.get("valor", 0)), str(dados.get("tipo", "unidades"))
                await carteira.alterar_limiar(pid, valor, tipo)
                sufixo = "%" if tipo == "percentual" else ""
                texto = f"{nome(pid, pid)} passa a trocar quando o saldo cair abaixo de {valor:g}{sufixo}."
            elif comando == "ia_responder_troca":
                if dados.get("trocar") and dados.get("para"):
                    pid = str(dados["para"])
                    await carteira.fixar_provedor(pid)
                    texto = f"Trocado para {nome(pid, pid)} (modo manual). Repetindo o pedido…"
                    repetir = str(dados.get("texto") or "") or None
                else:
                    texto = f"Mantido em {nome(carteira.fixado, carteira.fixado)}. Nada foi trocado."
            else:
                return
        except ValueError as exc:
            self._emit("ia_aviso", {"texto": str(exc), "tom": "error"})
            return
        await self._atualizar_ia_status()
        self._emit("ia_aviso", {"texto": texto, "tom": "ok"})
        self._emit_snapshot()
        if repetir:
            await self._handle_chat(repetir)

    async def _atualizar_ia_status(self) -> None:
        """Estado das IAs para o painel (mesma fonte que o roteador usa)."""
        roteador = getattr(self._director, "_roteador", None) if self._director else None
        if roteador is None:
            return
        carteira = roteador.carteira
        provedores = []
        try:
            for pid in carteira.ordem:
                info = await carteira.obter_estado_provedor(pid)
                if info is None:
                    continue
                provedores.append(
                    {
                        "id": info.id,
                        "nome": info.nome,
                        "categoria": info.categoria,
                        "status": info.status,
                        "motivo": carteira._motivo_indisponivel(info) or "",
                        "habilitado": info.habilitado,
                        "controla_saldo": info.controla_saldo,
                        "saldo": info.saldo_atual,
                        "saldo_inicial": info.saldo_inicial,
                        "unidade": info.unidade,
                        "fonte_saldo": info.fonte_saldo,
                        "limiar": info.limiar,
                        "latencia_ms": info.latencia_media_ms,
                        "taxa_sucesso": info.taxa_sucesso,
                        "modelo": info.modelo,
                    }
                )
        except Exception:
            logger.exception("Falha ao montar o estado das IAs")
            return
        self._ia_status = {
            "modo": carteira.modo,
            "fixado": carteira.fixado,
            "ultimo": carteira.ultimo_provedor,
            "ultimo_modelo": carteira.ultimo_modelo,
            "ultima_latencia_ms": carteira.ultima_latencia_ms,
            "provedores": provedores,
        }

    def _pipeline_snapshot(self) -> dict[str, Any]:
        """Estado resumido do pipeline de negócio para o painel."""

        if self._treasury is None:
            return {}
        try:
            state = self._treasury.state()
            offers = self._collector.list_offers(limit=30) if self._collector else []
            active = self._treasury.active_test()
            progress = self._treasury.progress(active.id) if active else None
        except Exception:
            logger.exception("Falha ao montar o snapshot do pipeline")
            return {}
        return {
            "cash": state.to_dict(),
            "goal": self._treasury.goal_progress(self.settings.monthly_goal),
            "offers": [
                {
                    "id": offer.id,
                    "name": offer.name,
                    "niche": offer.niche,
                    "price": offer.price,
                    "commission": offer.commission,
                    "score": offer.score,
                    "status": offer.status,
                    "platform": offer.platform,
                    "found_at": offer.found_at.isoformat() if offer.found_at else None,
                }
                for offer in offers
            ],
            "test": progress.to_dict() if progress else None,
        }

    def stop(self) -> None:
        """Encerra o loop e a thread sem deixar tarefas pendentes."""

        if self._loop is None or self._thread is None:
            return
        try:
            if not self._loop.is_closed():
                future = asyncio.run_coroutine_threadsafe(self._shutdown(), self._loop)
                future.result(timeout=10)
                self._loop.call_soon_threadsafe(self._loop.stop)
        except (RuntimeError, TimeoutError, asyncio.CancelledError):
            logger.debug("Orquestrador já estava encerrando", exc_info=True)
        finally:
            self._thread.join(timeout=6)

    async def _shutdown(self) -> None:
        # Parar agentes reais
        if self._minerador_real:
            self._minerador_real.stop()
            await self._minerador_real.shutdown()
        if self._tendencias_real:
            self._tendencias_real.stop()
            await self._tendencias_real.shutdown()
        if self._analista_metricas_real:
            self._analista_metricas_real.stop()

        # Cancelar a análise NSI em andamento (ela roda em thread própria).
        if self._nsi_runner is not None:
            self._nsi_runner.cancelar()
        if self._nsi_task is not None:
            self._nsi_task.cancel()

        # Cancelar tasks periódicas (snapshot e conversas)
        for periodica in (self._snapshot_task, self._conversas_task, self._pipeline_task, self._mensageiro_task,
                          self._rh_task):
            if periodica:
                periodica.cancel()

        # Cancelar tarefas de agentes reais
        for task in self._real_agent_tasks:
            task.cancel()
        if self._real_agent_tasks:
            await asyncio.gather(*self._real_agent_tasks, return_exceptions=True)

        # Cancelar tarefas simuladas
        for task in self._simulation_tasks:
            task.cancel()
        if self._simulation_tasks:
            await asyncio.gather(*self._simulation_tasks, return_exceptions=True)
        # A equipe contratada fica salva no banco; o processo volta à equipe original.
        restaurar_equipe_base()
