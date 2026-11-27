"""Serviço do Diretor: conversa local, persistida e com fallback honesto."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any

from ..config.settings import Settings
from ..dados.models import HardwareProfile as HardwareProfileModel
from ..dados.repository import Repository
from .hardware import HardwareDetector, HardwareProfile, choose_model
from .prompts import DIRECTOR_SYSTEM_PROMPT
from .provedores import (
    ProvedorIA,
    RoteadorIA,
    avisar_pii_no_chat,
    contem_pii,
)
from .provedores.base import NOMES_CURTOS, SemIADisponivel
from .schemas import DirectorReply

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class IAHealth:
    online: bool
    selected_model: str
    recommended_model: str
    installed_models: list[str]
    message: str

    def to_dict(self) -> dict[str, object]:
        return {
            "online": self.online,
            "selected_model": self.selected_model,
            "recommended_model": self.recommended_model,
            "installed_models": self.installed_models,
            "message": self.message,
        }


class DirectorService:
    def __init__(
        self,
        repository: Repository,
        settings: Settings,
        detector: HardwareDetector | None = None,
    ) -> None:
        self.repository = repository
        self.settings = settings
        self.detector = detector or HardwareDetector()
        self.hardware: HardwareProfile | None = None

        # Roteador + Carteira (FASE 2)
        self._roteador: RoteadorIA | None = None

        self.health = IAHealth(
            online=False,
            selected_model="",
            recommended_model="",
            installed_models=[],
            message="IA ainda não verificada.",
        )
        # Deduplicação de erro repetido: (motivo, instante, contador)
        self._ultimo_fallback: tuple[str, float, int] | None = None
        self.ultimo_provedor: str = ""
        self.ultimo_modelo: str = ""
        self.ultima_latencia_ms: int = 0

    def _criar_provedores(self) -> dict[str, ProvedorIA]:
        """Cria TODOS os provedores. Criar não faz rede; quem decide se um provedor
        é usado é a lista de habilitados da carteira (que o painel pode mudar sem
        reiniciar o app)."""
        from .provedores import (
            ClaudeCodeProvedor,
            CloudflareProvedor,
            GroqProvedor,
            OllamaProvedor,
        )

        return {
            "ollama": OllamaProvedor(
                base_url=self.settings.ollama_url,
                timeout_seconds=self.settings.ollama_timeout_seconds,
            ),
            "groq": GroqProvedor(
                api_key=self.settings.groq_api_key,
                modelo=self.settings.groq_modelo,
            ),
            "cloudflare": CloudflareProvedor(
                account_id=self.settings.cloudflare_account_id,
                api_token=self.settings.cloudflare_api_token,
                modelo=self.settings.cloudflare_modelo,
            ),
            "claude_code": ClaudeCodeProvedor(
                max_por_hora=self.settings.claude_code_max_por_hora,
                max_por_dia=self.settings.claude_code_max_por_dia,
            ),
        }

    async def initialize(self) -> IAHealth:
        self.hardware = await self.detector.detect_async()

        # Criar provedores e roteador
        provedores = self._criar_provedores()
        self._roteador = RoteadorIA(self.repository, self.settings, provedores)
        await self._roteador.inicializar()

        # Escolhe o modelo local pelo hardware (só nomes instalados).
        ollama = provedores["ollama"]
        installed: list[str] = []
        try:
            installed = await ollama.client.list_models()
        except Exception as exc:  # Ollama fechado: segue; verificar() explica o motivo
            logger.info("Ollama não respondeu na inicialização: %s", exc)
        recommended, selected = choose_model(
            self.hardware.ram_gb, self.hardware.vram_gb, installed
        )
        ollama.set_model(selected, recomendado=recommended)
        await self.atualizar_saude(forcar=True)
        self.health.recommended_model = recommended
        self.health.installed_models = installed

        profile = HardwareProfileModel(
            ram_gb=self.hardware.ram_gb,
            vram_gb=self.hardware.vram_gb,
            gpu_name=self.hardware.gpu_name,
            recommended_model=recommended,
            selected_model=self.health.selected_model,
        )
        profile.id = "pc-atual"
        self.repository.save_hardware_profile(profile)
        return self.health

    async def atualizar_saude(self, *, forcar: bool = False) -> IAHealth:
        """Saúde da IA a partir do MESMO estado que o roteador usa para decidir.

        Antes havia duas checagens independentes (uma no boot, outra no roteador),
        e o painel podia dizer "IA pronta" enquanto o roteador recusava o Ollama.
        """
        if self._roteador is None:
            return self.health
        carteira = self._roteador.carteira
        motivos: dict[str, str] = {}
        for pid in carteira.ordem:
            if pid not in self._roteador.provedores:
                continue
            if forcar and pid in carteira.habilitados:
                await carteira.status_provedor(pid, forcar=True)
            info = await carteira.obter_estado_provedor(pid)
            if info is None:
                continue
            motivo = carteira._motivo_indisponivel(info)
            if motivo is None:
                self.health.online = True
                self.health.selected_model = info.modelo
                self.health.message = f"IA pronta: {NOMES_CURTOS.get(pid, pid)} · {info.modelo}"
                return self.health
            motivos[pid] = motivo
        self.health.online = False
        self.health.selected_model = ""
        self.health.message = str(SemIADisponivel(motivos))
        return self.health

    async def respond(self, user_text: str, tipo_tarefa: str = "chat_diretor") -> DirectorReply:
        clean_text = user_text.strip()
        if not clean_text:
            return DirectorReply(
                resposta="Escreva um pedido para o Diretor.",
                acao="PEDIDO_VAZIO",
                fase=1,
            )

        self.repository.add_chat_message("user", clean_text, source="LOCAL")
        history = self.repository.recent_chat_messages(limit=12)

        # Contexto dinâmico: top nichos quentes do Tendências Real
        top_niches = self.repository.get_top_niches(limit=8)
        niche_context = ""
        if top_niches:
            lines = ["\n=== NICHOS QUENTES (últimos 7 dias) ==="]
            for s in top_niches:
                lines.append(
                    f"- {s.niche} ({s.category}): heat={s.heat_score:.0f}/100, "
                    f"{s.ad_count_7d} anúncios, ticket médio R$ {s.avg_ticket_estimate:.0f}, "
                    f"fontes: {s.top_sources}"
                )
            niche_context = "\n".join(lines) + "\n"

        system_prompt = DIRECTOR_SYSTEM_PROMPT + niche_context

        # Filtrar mensagens locais/fallback do histórico enviado ao modelo
        messages = [{"role": "system", "content": system_prompt}]
        for item in history:
            if hasattr(item, 'source') and item.source in ("LOCAL", "FALLBACK"):
                continue
            messages.append({"role": item.role, "content": item.content})

        # Adicionar mensagem do usuário
        messages.append({"role": "user", "content": clean_text})

        # Aviso de PII se forçado para Ollama
        aviso_pii = ""
        if contem_pii(messages):
            # O roteador já força Ollama, mas avisamos se não era o primeiro
            ordem = self._roteador.carteira._determinar_ordem(tipo_tarefa, messages)
            if ordem and ordem[0] != "ollama":
                aviso_pii = avisar_pii_no_chat(ordem[0])

        try:
            # Usa o roteador (que usa a carteira com fallback automático)
            resposta = await self._roteador.responder(
                messages,
                sistema=system_prompt,
                max_tokens=2000,
                json_schema={
                    "type": "object",
                    "properties": {
                        "resposta": {"type": "string", "minLength": 1, "maxLength": 8000},
                        "acao": {"type": "string", "maxLength": 120},
                        "fase": {"type": "integer", "minimum": 1, "maximum": 6},
                    },
                    "required": ["resposta", "acao", "fase"],
                    "additionalProperties": False,
                },
                timeout=60,
                tarefa=tipo_tarefa,
            )

            # Validar resposta
            reply = DirectorReply.model_validate_json(resposta.texto)

            source = f"{resposta.provedor.upper()}"
            self.ultimo_provedor = resposta.provedor
            self.ultimo_modelo = resposta.modelo
            self.ultima_latencia_ms = resposta.latencia_ms
            self._ultimo_fallback = None
            if aviso_pii:
                reply.resposta = f"{aviso_pii}\n\n{reply.resposta}"

            self.repository.add_chat_message("assistant", reply.resposta, source=source)
            await self.atualizar_saude()
            return reply

        except SemIADisponivel as exc:
            logger.warning("%s", exc)
            await self.atualizar_saude()
            return self._registrar_fallback(str(exc))
        except Exception as exc:
            logger.exception("Erro no roteador de IA")
            await self.atualizar_saude()
            return self._registrar_fallback(f"Erro no roteador: {exc}")

    def _registrar_fallback(self, reason: str) -> DirectorReply:
        """Mesmo erro em menos de 60 s não vira outra mensagem: ganha contador (×N)."""
        agora = time.monotonic()
        anterior = self._ultimo_fallback
        if anterior and anterior[0] == reason and agora - anterior[1] < 60:
            contador = anterior[2] + 1
            self._ultimo_fallback = (reason, agora, contador)
            reply = self._fallback(reason)
            reply.resposta = f"{reply.resposta} (×{contador})"
            return reply
        self._ultimo_fallback = (reason, agora, 1)
        reply = self._fallback(reason)
        self.repository.add_chat_message("assistant", reply.resposta, source="FALLBACK")
        return reply

    @staticmethod
    def _fallback(reason: str) -> DirectorReply:
        return DirectorReply(
            resposta=f"Não consegui responder. {reason}",
            acao="IA_INDISPONIVEL",
            fase=1,
        )

    # ===== Delegação para painel/observabilidade =====

    async def obter_estado_provedor(self, provedor_id: str):
        if self._roteador:
            return await self._roteador.obter_estado_provedor(provedor_id)
        return None

    async def obter_todos_estados(self) -> dict[str, Any]:
        if self._roteador:
            return await self._roteador.obter_todos_estados()
        return {}

    async def obter_historico_trocas(self, limite: int = 50) -> list[dict[str, Any]]:
        if self._roteador:
            return await self._roteador.obter_historico_trocas(limite)
        return []

    async def obter_estatisticas_hoje(self) -> dict[str, Any]:
        if self._roteador:
            return await self._roteador.obter_estatisticas_hoje()
        return {}

    # Operações manuais (Painel)
    async def fixar_provedor(self, provedor_id: str) -> None:
        if self._roteador:
            await self._roteador.fixar_provedor(provedor_id)

    async def atualizar_saldo_manual(self, provedor_id: str, novo_saldo: float) -> None:
        if self._roteador:
            await self._roteador.atualizar_saldo_manual(provedor_id, novo_saldo)

    async def alterar_limiar(self, provedor_id: str, valor: float, tipo: str) -> None:
        if self._roteador:
            await self._roteador.alterar_limiar(provedor_id, valor, tipo)

    async def reordenar_fila(self, nova_ordem: list[str]) -> None:
        if self._roteador:
            await self._roteador.reordenar_fila(nova_ordem)

    async def habilitar_provedor(self, provedor_id: str, habilitado: bool) -> None:
        if self._roteador:
            await self._roteador.habilitar_provedor(provedor_id, habilitado)
