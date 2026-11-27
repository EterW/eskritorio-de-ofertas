"""Carteira de Créditos — saldo, consumo e troca automática de provedores.

Três fontes de saldo (prioridade decrescente):
a) REAL: o provedor informa o restante (ex.: headers da Groq) → fonte_saldo="real"
b) ESTIMADO: soma o consumo de cada chamada e desconta do saldo configurado → "estimado"
c) MANUAL: o usuário digita o saldo atual no painel → recalibra a estimativa → "manual"

Regras principais:
- Ordem padrão: groq → cloudflare → claude_code → ollama.
- Provedor "gratuito_local" (Ollama) NÃO tem saldo nem limiar: nunca vira
  "reserva" nem "esgotado". Só fica fora se estiver offline ou desabilitado.
- Troca PREVENTIVA: se saldo_atual − custo estimado < limiar, o provedor vira
  "reserva" e a chamada vai para o próximo.
- Falha na hora (429, crédito esgotado, indisponível, resposta inválida): a MESMA
  chamada é refeita no próximo da ordem. O motivo de cada provedor é guardado.
- Se ninguém atender, levanta ``SemIADisponivel`` com o motivo REAL de cada um.
- Modo manual: usa só o provedor fixado. Sem rede de segurança, não troca sozinho.
- Preferências (modo, fixado, ordem, habilitados) ficam em app_state["ia_prefs"].
- O lock protege decisão de estado e débito de saldo. A chamada de rede em si
  roda FORA do lock, para uma conversa lenta não travar o chat do Diretor.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from sqlmodel import Session, col, select

from escritorio.config.settings import Settings
from escritorio.dados.models import ChamadaIA, SaldoProvedor
from escritorio.dados.repository import Repository

from .base import (
    CreditoEsgotado,
    LimiteAtingido,
    NOMES_CURTOS,
    ProvedorIA,
    ProvedorIndisponivel,
    RespostaIA,
    RespostaInvalida,
    SemIADisponivel,
    StatusProvedor,
)

logger = logging.getLogger(__name__)

Modo = Literal["automatico", "manual"]
FonteSaldo = Literal["real", "estimado", "manual"]
StatusProvedorCarteira = Literal[
    "ativo", "pronto", "reserva", "esgotado", "cooldown", "offline", "desabilitado"
]

PREFS_KEY = "ia_prefs"
CACHE_STATUS_S = 30.0
COOLDOWN_PADRAO_S = 60.0


def _aware(dt: datetime | None) -> datetime | None:
    """SQLite devolve datetime sem fuso; tratamos tudo como UTC."""
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


@dataclass(slots=True)
class InfoProvedor:
    """Estado do provedor na carteira (lido pelo painel e pelo roteador)."""

    id: str
    nome: str
    categoria: str
    habilitado: bool
    online: bool
    motivo_status: str
    controla_saldo: bool
    saldo_atual: float
    saldo_inicial: float
    unidade: str
    fonte_saldo: FonteSaldo
    limiar: float
    limiar_tipo: str  # "unidades" | "percentual"
    status: StatusProvedorCarteira
    cooldown_ate: datetime | None
    proximo_reset: datetime | None
    latencia_media_ms: float
    taxa_sucesso: float
    consumo_estimado_proxima: float
    modelo: str = ""


class CarteiraCreditos:
    """Gerencia saldos, escolhe provedor e registra chamadas."""

    def __init__(
        self,
        repository: Repository,
        settings: Settings,
        provedores: dict[str, ProvedorIA],
    ) -> None:
        self.repository = repository
        self.settings = settings
        self.provedores = provedores
        self._lock = asyncio.Lock()
        self._troca_callbacks: list[Callable[..., Any]] = []
        self._cooldowns: dict[str, datetime] = {}
        self._status_cache: dict[str, tuple[datetime, StatusProvedor]] = {}
        self.ultimo_provedor: str | None = None
        self.ultimo_modelo: str = ""
        self.ultima_latencia_ms: int = 0
        self.ultimos_motivos: dict[str, str] = {}
        self.modo: Modo = "manual" if settings.ia_modo == "manual" else "automatico"
        self.fixado: str | None = None
        self.ordem: list[str] = list(settings.ia_ordem)
        self.habilitados: set[str] = set(settings.ia_provedores_habilitados)
        self._carregar_prefs()

    # ===== Preferências =====

    def _carregar_prefs(self) -> None:
        prefs = self.repository.get_state(PREFS_KEY, None)
        if not isinstance(prefs, dict):
            return
        if prefs.get("modo") in ("automatico", "manual"):
            self.modo = prefs["modo"]
        fixado = prefs.get("fixado")
        self.fixado = fixado if isinstance(fixado, str) else None
        ordem = prefs.get("ordem")
        if isinstance(ordem, list) and all(isinstance(p, str) for p in ordem):
            self.ordem = ordem
        habilitados = prefs.get("habilitados")
        if isinstance(habilitados, list):
            self.habilitados = {p for p in habilitados if isinstance(p, str)}

    def _salvar_prefs(self) -> None:
        self.repository.set_state(
            PREFS_KEY,
            {
                "modo": self.modo,
                "fixado": self.fixado,
                "ordem": self.ordem,
                "habilitados": sorted(self.habilitados),
            },
        )

    # ===== Inicialização / Reset =====

    async def inicializar(self) -> None:
        """Garante registro de saldo para provedores com saldo configurado."""
        with Session(self.repository.engine) as session:
            for provedor_id, config in self.settings.ia_saldos.items():
                if session.get(SaldoProvedor, provedor_id) is not None:
                    continue
                limiar = config.get("limiar_troca", {})
                session.add(
                    SaldoProvedor(
                        id=provedor_id,
                        unidade=config.get("unidade", "requisicoes"),
                        saldo_atual=float(config.get("saldo_inicial", 0)),
                        saldo_inicial=float(config.get("saldo_inicial", 0)),
                        fonte_saldo="estimado",
                        proximo_reset=self._calcular_proximo_reset(
                            config.get("periodo_reset", "diario"),
                            config.get("hora_reset", "00:00"),
                        ),
                        limiar_troca_valor=float(limiar.get("valor", 5)),
                        limiar_troca_tipo=limiar.get("tipo", "unidades"),
                    )
                )
            session.commit()

    def _calcular_proximo_reset(self, periodo: str, hora_reset: str) -> datetime:
        agora = datetime.now(timezone.utc)
        if periodo == "nunca":
            return datetime.max.replace(tzinfo=timezone.utc)
        h, m = map(int, hora_reset.split(":"))
        alvo = agora.replace(hour=h, minute=m, second=0, microsecond=0)
        if alvo > agora:
            return alvo
        if periodo == "mensal":
            if alvo.month == 12:
                return alvo.replace(year=alvo.year + 1, month=1)
            return alvo.replace(month=alvo.month + 1)
        return alvo + timedelta(days=1)

    async def _verificar_resets(self) -> None:
        agora = datetime.now(timezone.utc)
        with Session(self.repository.engine) as session:
            for saldo in session.exec(select(SaldoProvedor)).all():
                reset = _aware(saldo.proximo_reset)
                if reset is None or reset > agora:
                    continue
                config = self.settings.ia_saldos.get(saldo.id, {})
                saldo.saldo_atual = float(config.get("saldo_inicial", saldo.saldo_inicial))
                saldo.saldo_inicial = saldo.saldo_atual
                saldo.fonte_saldo = "estimado"
                saldo.atualizado_em = agora
                saldo.proximo_reset = self._calcular_proximo_reset(
                    config.get("periodo_reset", "diario"), config.get("hora_reset", "00:00")
                )
                session.add(saldo)
                logger.info("Reset de saldo de %s: %.2f %s", saldo.id, saldo.saldo_atual, saldo.unidade)
            session.commit()

    # ===== Status (fonte única de verdade) =====

    async def status_provedor(self, provedor_id: str, *, forcar: bool = False) -> StatusProvedor:
        """Saúde do provedor com cache de 30 s. Painel e roteador usam ESTE método."""
        provedor = self.provedores.get(provedor_id)
        if provedor is None:
            return StatusProvedor(online=False, motivo="não configurado", latencia_ms=0, modelo="")
        agora = datetime.now(timezone.utc)
        cache = self._status_cache.get(provedor_id)
        if cache and not forcar and (agora - cache[0]).total_seconds() < CACHE_STATUS_S:
            return cache[1]
        try:
            status = await provedor.verificar()
        except Exception as exc:  # verificar() não deveria levantar; se levantar, registramos
            logger.exception("verificar() de %s levantou exceção", provedor_id)
            status = StatusProvedor(online=False, motivo=f"erro ao verificar: {exc}", latencia_ms=0, modelo="")
        self._status_cache[provedor_id] = (agora, status)
        return status

    def _invalidar_status(self, provedor_id: str) -> None:
        self._status_cache.pop(provedor_id, None)

    async def obter_estado_provedor(self, provedor_id: str) -> InfoProvedor | None:
        provedor = self.provedores.get(provedor_id)
        if provedor is None:
            return None

        habilitado = provedor_id in self.habilitados
        if habilitado:
            status = await self.status_provedor(provedor_id)
        else:
            status = StatusProvedor(online=False, motivo="desabilitado", latencia_ms=0, modelo="")

        controla_saldo = provedor.categoria != "gratuito_local"
        with Session(self.repository.engine) as session:
            saldo = session.get(SaldoProvedor, provedor_id) if controla_saldo else None
            if saldo is not None:
                session.expunge(saldo)
        if saldo is None:
            # Sem saldo configurado (ou gratuito local): sem controle de saldo.
            controla_saldo = False

        latencia_media, taxa_sucesso = self._estatisticas_recentes(provedor_id)
        cooldown_ate = self._obter_cooldown_ate(provedor_id)

        info = InfoProvedor(
            id=provedor_id,
            nome=provedor.nome_exibicao,
            categoria=provedor.categoria,
            habilitado=habilitado,
            online=status.online,
            motivo_status=status.motivo,
            controla_saldo=controla_saldo,
            saldo_atual=saldo.saldo_atual if saldo else 0.0,
            saldo_inicial=saldo.saldo_inicial if saldo else 0.0,
            unidade=saldo.unidade if saldo else "",
            fonte_saldo=(saldo.fonte_saldo if saldo else "estimado"),  # type: ignore[arg-type]
            limiar=self._limiar_efetivo(saldo) if saldo else 0.0,
            limiar_tipo=saldo.limiar_troca_tipo if saldo else "unidades",
            status="pronto",
            cooldown_ate=cooldown_ate,
            proximo_reset=_aware(saldo.proximo_reset) if saldo else None,
            latencia_media_ms=latencia_media,
            taxa_sucesso=taxa_sucesso,
            consumo_estimado_proxima=self._estimar_consumo_proximo(provedor_id) if controla_saldo else 0.0,
            modelo=status.modelo,
        )
        info.status = self._calcular_status(info)
        return info

    def _calcular_status(self, info: InfoProvedor) -> StatusProvedorCarteira:
        if not info.habilitado:
            return "desabilitado"
        if not info.online:
            return "offline"
        if info.cooldown_ate is not None:
            return "cooldown"
        if info.controla_saldo:
            if info.saldo_atual <= 0:
                return "esgotado"
            if info.saldo_atual <= info.limiar:
                return "reserva"
        if info.id == self.ultimo_provedor:
            return "ativo"
        return "pronto"

    @staticmethod
    def _limiar_efetivo(saldo: SaldoProvedor) -> float:
        if saldo.limiar_troca_tipo == "percentual":
            return saldo.saldo_inicial * (saldo.limiar_troca_valor / 100.0)
        return saldo.limiar_troca_valor

    def _obter_cooldown_ate(self, provedor_id: str) -> datetime | None:
        ate = self._cooldowns.get(provedor_id)
        if ate is None:
            return None
        if ate <= datetime.now(timezone.utc):
            del self._cooldowns[provedor_id]
            return None
        return ate

    def _motivo_indisponivel(self, info: InfoProvedor) -> str | None:
        """Motivo curto e honesto para não usar o provedor agora (None = pode usar)."""
        if not info.habilitado:
            return "desabilitado"
        if not info.online:
            return info.motivo_status or "offline"
        if info.cooldown_ate is not None:
            restante = int((info.cooldown_ate - datetime.now(timezone.utc)).total_seconds())
            return f"limite atingido, volta em {max(restante, 0)} s"
        if info.controla_saldo and info.saldo_atual - info.consumo_estimado_proxima < info.limiar:
            return f"reserva (saldo {info.saldo_atual:g} {info.unidade}, limiar {info.limiar:g})"
        return None

    def _estatisticas_recentes(self, provedor_id: str) -> tuple[float, float]:
        with Session(self.repository.engine) as session:
            chamadas = session.exec(
                select(ChamadaIA)
                .where(ChamadaIA.provedor == provedor_id)
                .order_by(col(ChamadaIA.data).desc())
                .limit(20)
            ).all()
        if not chamadas:
            return 0.0, 1.0
        latencia_media = sum(c.latencia_ms for c in chamadas) / len(chamadas)
        taxa_sucesso = sum(1 for c in chamadas if c.sucesso) / len(chamadas)
        return latencia_media, taxa_sucesso

    def _estimar_consumo_proximo(self, provedor_id: str) -> float:
        with Session(self.repository.engine) as session:
            chamadas = session.exec(
                select(ChamadaIA)
                .where(ChamadaIA.provedor == provedor_id, col(ChamadaIA.sucesso).is_(True))
                .order_by(col(ChamadaIA.data).desc())
                .limit(10)
            ).all()
        if not chamadas:
            return 1.0
        return sum(c.consumo_unidades for c in chamadas) / len(chamadas)

    # ===== Decisão e Execução =====

    def _fila_completa(self, tarefa: str) -> list[str]:
        """Fila da tarefa SEM filtrar habilitados (para explicar quem ficou de fora)."""
        roteamento = self.settings.roteamento_ia.get(tarefa)
        base = roteamento if roteamento else self.ordem
        # Respeita a ordem escolhida pelo usuário entre os provedores da tarefa.
        posicao = {p: i for i, p in enumerate(self.ordem)}
        return sorted(base, key=lambda p: posicao.get(p, len(posicao)))

    def _determinar_ordem(self, tarefa: str, mensagens: list[dict[str, str]]) -> list[str]:
        from .privacidade import contem_pii

        if contem_pii(mensagens):
            return ["ollama"]
        if self.modo == "manual" and self.fixado:
            if self.settings.manual_com_rede_de_seguranca:
                resto = [p for p in self._fila_completa(tarefa) if p != self.fixado]
                return [self.fixado, *resto]
            return [self.fixado]
        return self._fila_completa(tarefa)

    async def escolher_e_executar(
        self,
        mensagens: list[dict[str, str]],
        *,
        sistema: str,
        max_tokens: int,
        json_schema: dict[str, Any] | None = None,
        timeout: float = 60,
        tarefa: str = "chat_diretor",
    ) -> RespostaIA:
        """Escolhe provedor, executa, registra e faz fallback. Nunca engole o motivo."""
        async with self._lock:
            await self._verificar_resets()
        ordem = self._determinar_ordem(tarefa, mensagens)
        motivos: dict[str, str] = {}
        anterior: str | None = None

        for indice, provedor_id in enumerate(ordem):
            provedor = self.provedores.get(provedor_id)
            if provedor is None:
                motivos[provedor_id] = "não configurado"
                continue
            info = await self.obter_estado_provedor(provedor_id)
            assert info is not None
            motivo = self._motivo_indisponivel(info)
            if motivo is not None:
                motivos[provedor_id] = motivo
                if info.habilitado and info.online and motivo.startswith("reserva"):
                    proximo = ordem[indice + 1] if indice + 1 < len(ordem) else None
                    await self._emitir_troca(provedor_id, proximo, motivo)
                continue

            try:
                resposta = await provedor.responder(
                    mensagens,
                    sistema=sistema,
                    max_tokens=max_tokens,
                    json_schema=json_schema,
                    timeout=timeout,
                )
            except (ProvedorIndisponivel, LimiteAtingido, CreditoEsgotado, RespostaInvalida) as exc:
                logger.warning("Provedor %s falhou: %s", provedor_id, exc)
                motivos[provedor_id] = str(exc)[:160]
                await self._registrar_falha(tarefa, provedor_id, provedor, str(exc))
                if isinstance(exc, LimiteAtingido):
                    self._colocar_em_cooldown(provedor_id, exc.reset_em)
                elif isinstance(exc, CreditoEsgotado):
                    await self._marcar_esgotado(provedor_id)
                else:
                    self._invalidar_status(provedor_id)
                anterior = provedor_id
                continue
            except Exception as exc:
                logger.exception("Erro inesperado no provedor %s", provedor_id)
                motivos[provedor_id] = f"erro inesperado: {exc}"[:160]
                await self._registrar_falha(tarefa, provedor_id, provedor, f"inesperado: {exc}")
                self._invalidar_status(provedor_id)
                anterior = provedor_id
                continue

            await self._registrar_chamada(
                tarefa=tarefa,
                provedor=provedor_id,
                modelo=resposta.modelo,
                latencia_ms=resposta.latencia_ms,
                sucesso=True,
                erro="",
                tokens_entrada=resposta.tokens_entrada,
                tokens_saida=resposta.tokens_saida,
                consumo_unidades=resposta.custo_unidades,
            )
            if anterior is not None:
                await self._emitir_troca(anterior, provedor_id, motivos.get(anterior, "falha"))
            self.ultimo_provedor = provedor_id
            self.ultimo_modelo = resposta.modelo
            self.ultima_latencia_ms = resposta.latencia_ms
            self.ultimos_motivos = {}
            return resposta

        # Explica também quem nem entrou na fila da tarefa (para o usuário saber o que ligar).
        if self.modo != "manual" or not self.fixado:
            for pid in self.ordem:
                if pid not in motivos and pid not in ordem:
                    motivos[pid] = "fora da fila desta tarefa"
        self.ultimos_motivos = motivos
        raise SemIADisponivel(motivos)

    async def _registrar_falha(self, tarefa: str, provedor_id: str, provedor: ProvedorIA, erro: str) -> None:
        await self._registrar_chamada(
            tarefa=tarefa,
            provedor=provedor_id,
            modelo=getattr(provedor, "modelo", "") or "",
            latencia_ms=0,
            sucesso=False,
            erro=erro[:200],
            tokens_entrada=0,
            tokens_saida=0,
            consumo_unidades=0.0,
        )

    async def _registrar_chamada(
        self,
        *,
        tarefa: str,
        provedor: str,
        modelo: str,
        latencia_ms: int,
        sucesso: bool,
        erro: str,
        tokens_entrada: int,
        tokens_saida: int,
        consumo_unidades: float,
    ) -> None:
        """Registra a chamada e debita o saldo (sob lock: nunca fica negativo)."""
        async with self._lock:
            with Session(self.repository.engine) as session:
                saldo = session.get(SaldoProvedor, provedor)
                saldo_antes = saldo.saldo_atual if saldo else 0.0
                if saldo and sucesso:
                    saldo.saldo_atual = max(0.0, saldo.saldo_atual - consumo_unidades)
                    saldo.atualizado_em = datetime.now(timezone.utc)
                    session.add(saldo)
                saldo_depois = saldo.saldo_atual if saldo else 0.0
                session.add(
                    ChamadaIA(
                        tarefa=tarefa,
                        provedor=provedor,
                        modelo=modelo,
                        latencia_ms=latencia_ms,
                        sucesso=sucesso,
                        erro_curto=erro[:200],
                        tokens_entrada=tokens_entrada,
                        tokens_saida=tokens_saida,
                        consumo_unidades=consumo_unidades,
                        saldo_antes=saldo_antes,
                        saldo_depois=saldo_depois,
                    )
                )
                session.commit()
                if saldo and saldo.saldo_inicial > 0:
                    uso_pct = (saldo.saldo_inicial - saldo.saldo_atual) / saldo.saldo_inicial * 100
                    if uso_pct >= 80:
                        logger.warning("Alerta 80%% de uso: %s (%.1f%%)", provedor, uso_pct)

    def _colocar_em_cooldown(self, provedor_id: str, reset_em: datetime | None) -> None:
        agora = datetime.now(timezone.utc)
        ate = _aware(reset_em) if reset_em else None
        if ate is None or ate <= agora:
            ate = agora + timedelta(seconds=COOLDOWN_PADRAO_S)
        self._cooldowns[provedor_id] = ate
        logger.info("Cooldown de %s até %s", provedor_id, ate.isoformat())

    async def _marcar_esgotado(self, provedor_id: str) -> None:
        async with self._lock:
            with Session(self.repository.engine) as session:
                saldo = session.get(SaldoProvedor, provedor_id)
                if saldo:
                    saldo.saldo_atual = 0.0
                    saldo.fonte_saldo = "real"
                    saldo.atualizado_em = datetime.now(timezone.utc)
                    session.add(saldo)
                    session.commit()

    async def _emitir_troca(self, de: str, para: str | None, motivo: str) -> None:
        nome_de = NOMES_CURTOS.get(de, de)
        nome_para = NOMES_CURTOS.get(para, para) if para else "nenhum"
        msg = f"IA trocada: {nome_de} → {nome_para} ({motivo})"
        logger.info(msg)
        for cb in self._troca_callbacks:
            try:
                cb(de, para, motivo, msg)
            except Exception:
                logger.exception("Callback de troca falhou")

    def on_troca(self, callback: Callable[..., Any]) -> None:
        self._troca_callbacks.append(callback)

    async def alternativa_disponivel(self, excluir: str | None = None) -> str | None:
        """Primeiro provedor da fila que responderia agora (ignora ``excluir``)."""
        for pid in self.ordem:
            if pid == excluir or pid not in self.provedores:
                continue
            info = await self.obter_estado_provedor(pid)
            if info is not None and self._motivo_indisponivel(info) is None:
                return pid
        return None

    # ===== Operações manuais (painel) =====

    async def definir_modo(self, modo: str) -> None:
        if modo not in ("automatico", "manual"):
            raise ValueError("modo deve ser 'automatico' ou 'manual'")
        self.modo = modo  # type: ignore[assignment]
        if modo == "automatico":
            self.fixado = None
        self._salvar_prefs()

    async def fixar_provedor(self, provedor_id: str) -> None:
        """Modo manual: passa a usar só este provedor (habilita se estava desligado)."""
        if provedor_id not in self.provedores:
            raise ValueError(f"Provedor desconhecido: {provedor_id}")
        self.modo = "manual"
        self.fixado = provedor_id
        self.habilitados.add(provedor_id)
        self._salvar_prefs()

    async def atualizar_saldo_manual(self, provedor_id: str, novo_saldo: float) -> None:
        async with self._lock:
            with Session(self.repository.engine) as session:
                saldo = session.get(SaldoProvedor, provedor_id)
                if not saldo:
                    raise ValueError(f"Provedor sem saldo configurado: {provedor_id}")
                saldo.saldo_atual = max(0.0, novo_saldo)
                saldo.fonte_saldo = "manual"
                saldo.atualizado_em = datetime.now(timezone.utc)
                session.add(saldo)
                session.commit()

    async def alterar_limiar(self, provedor_id: str, valor: float, tipo: str) -> None:
        if tipo not in ("unidades", "percentual"):
            raise ValueError("tipo deve ser 'unidades' ou 'percentual'")
        async with self._lock:
            with Session(self.repository.engine) as session:
                saldo = session.get(SaldoProvedor, provedor_id)
                if not saldo:
                    raise ValueError(f"Provedor sem saldo configurado: {provedor_id}")
                saldo.limiar_troca_valor = valor
                saldo.limiar_troca_tipo = tipo
                session.add(saldo)
                session.commit()

    async def reordenar_fila(self, nova_ordem: list[str]) -> None:
        desconhecidos = [p for p in nova_ordem if p not in self.provedores]
        if desconhecidos:
            raise ValueError(f"Provedores desconhecidos: {desconhecidos}")
        faltando = [p for p in self.ordem if p not in nova_ordem]
        self.ordem = list(nova_ordem) + faltando
        self._salvar_prefs()
        logger.info("Fila reordenada: %s", " → ".join(self.ordem))

    async def habilitar_provedor(self, provedor_id: str, habilitado: bool) -> None:
        if provedor_id not in self.provedores:
            raise ValueError(f"Provedor desconhecido: {provedor_id}")
        if habilitado:
            self.habilitados.add(provedor_id)
        else:
            self.habilitados.discard(provedor_id)
            if self.fixado == provedor_id:
                self.fixado = None
                self.modo = "automatico"
        self._invalidar_status(provedor_id)
        self._salvar_prefs()

    # ===== Histórico =====

    async def obter_historico_trocas(self, limite: int = 50) -> list[dict[str, Any]]:
        with Session(self.repository.engine) as session:
            chamadas = session.exec(
                select(ChamadaIA).order_by(col(ChamadaIA.data).desc()).limit(limite)
            ).all()
            return [
                {
                    "data": c.data.isoformat(),
                    "tarefa": c.tarefa,
                    "provedor": c.provedor,
                    "modelo": c.modelo,
                    "sucesso": c.sucesso,
                    "erro": c.erro_curto,
                    "consumo": c.consumo_unidades,
                    "saldo_antes": c.saldo_antes,
                    "saldo_depois": c.saldo_depois,
                }
                for c in chamadas
            ]

    async def obter_estatisticas_hoje(self) -> dict[str, Any]:
        inicio = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        with Session(self.repository.engine) as session:
            chamadas = list(
                session.exec(
                    select(ChamadaIA)
                    .where(ChamadaIA.data >= inicio)
                    .order_by(col(ChamadaIA.data).asc())
                ).all()
            )
        trocas = 0
        ultima: dict[str, Any] | None = None
        for anterior, atual in zip(chamadas, chamadas[1:], strict=False):
            if atual.provedor != anterior.provedor:
                trocas += 1
                ultima = {"hora": atual.data.strftime("%H:%M"), "de": anterior.provedor, "para": atual.provedor}
        return {"total_chamadas": len(chamadas), "trocas": trocas, "ultima_troca": ultima}
