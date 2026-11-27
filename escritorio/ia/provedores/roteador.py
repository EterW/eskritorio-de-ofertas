"""Roteador de IA — camada fina sobre a CarteiraCreditos para o DirectorService.

O DirectorService chama RoteadorIA.responder() com o tipo de tarefa,
e o roteador usa a carteira para escolher provedor, executar e fazer fallback.

Isso mantém o DirectorService simples e delega toda a lógica de
carteira/fallback/roteamento para esta classe.
"""

from __future__ import annotations

from typing import Any

from escritorio.config.settings import Settings
from escritorio.dados.repository import Repository
from .base import ProvedorIA, RespostaIA
from .carteira import CarteiraCreditos


class RoteadorIA:
    """Interface única para o DirectorService obter respostas de IA."""

    def __init__(
        self,
        repository: Repository,
        settings: Settings,
        provedores: dict[str, ProvedorIA],
    ) -> None:
        self.repository = repository
        self.settings = settings
        self.provedores = provedores
        self.carteira = CarteiraCreditos(repository, settings, provedores)

    async def inicializar(self) -> None:
        """Inicializa a carteira (saldos, resets)."""
        await self.carteira.inicializar()

    async def responder(
        self,
        mensagens: list[dict[str, str]],
        *,
        sistema: str,
        max_tokens: int,
        json_schema: dict[str, Any] | None = None,
        timeout: float = 60,
        tarefa: str = "chat_diretor",
    ) -> RespostaIA:
        """Obtém resposta da IA usando a carteira (fallback automático)."""
        return await self.carteira.escolher_e_executar(
            mensagens,
            sistema=sistema,
            max_tokens=max_tokens,
            json_schema=json_schema,
            timeout=timeout,
            tarefa=tarefa,
        )

    # ===== Delegação para painel/observabilidade =====

    async def obter_estado_provedor(self, provedor_id: str):
        return await self.carteira.obter_estado_provedor(provedor_id)

    async def obter_todos_estados(self) -> dict[str, Any]:
        estados = {}
        for pid in self.carteira.ordem:
            if pid in self.provedores:
                estados[pid] = await self.carteira.obter_estado_provedor(pid)
        return estados

    async def definir_modo(self, modo: str) -> None:
        await self.carteira.definir_modo(modo)

    async def obter_historico_trocas(self, limite: int = 50) -> list[dict[str, Any]]:
        return await self.carteira.obter_historico_trocas(limite)

    async def obter_estatisticas_hoje(self) -> dict[str, Any]:
        return await self.carteira.obter_estatisticas_hoje()

    # ===== Operações manuais (Painel) =====

    async def fixar_provedor(self, provedor_id: str) -> None:
        await self.carteira.fixar_provedor(provedor_id)

    async def atualizar_saldo_manual(self, provedor_id: str, novo_saldo: float) -> None:
        await self.carteira.atualizar_saldo_manual(provedor_id, novo_saldo)

    async def alterar_limiar(self, provedor_id: str, valor: float, tipo: str) -> None:
        await self.carteira.alterar_limiar(provedor_id, valor, tipo)

    async def reordenar_fila(self, nova_ordem: list[str]) -> None:
        await self.carteira.reordenar_fila(nova_ordem)

    async def habilitar_provedor(self, provedor_id: str, habilitado: bool) -> None:
        await self.carteira.habilitar_provedor(provedor_id, habilitado)

    def on_troca(self, callback):
        self.carteira.on_troca(callback)
