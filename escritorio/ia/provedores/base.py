"""Contrato base e dataclasses para provedores de IA."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(slots=True)
class RespostaIA:
    """Resposta padronizada de um provedor de IA."""
    texto: str
    provedor: str
    modelo: str
    latencia_ms: int
    tokens_entrada: int
    tokens_saida: int
    custo_unidades: float
    headers_limite: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class StatusProvedor:
    """Status de saúde de um provedor."""
    online: bool
    motivo: str
    latencia_ms: int
    modelo: str


class ProvedorErro(Exception):
    """Erro base de provedor."""
    pass


class ProvedorIndisponivel(ProvedorErro):
    """Provedor offline, sem chave, ou erro 401/403."""
    pass


class LimiteAtingido(ProvedorErro):
    """Limite de taxa atingido (429 ou cota excedida)."""
    def __init__(self, mensagem: str, reset_em: datetime | None = None):
        super().__init__(mensagem)
        self.reset_em = reset_em


class CreditoEsgotado(ProvedorErro):
    """Crédito/cota da conta esgotado."""
    pass


class RespostaInvalida(ProvedorErro):
    """Resposta não é JSON válido ou não passa no schema."""
    pass


NOMES_CURTOS = {
    "groq": "Groq",
    "cloudflare": "Cloudflare",
    "claude_code": "Claude Code",
    "ollama": "Ollama",
}


class SemIADisponivel(ProvedorIndisponivel):
    """Nenhum provedor conseguiu atender. Guarda o motivo REAL de cada um."""

    def __init__(self, motivos: dict[str, str]):
        self.motivos = dict(motivos)
        partes = []
        for pid, motivo in self.motivos.items():
            nome = NOMES_CURTOS.get(pid, pid)
            partes.append(f"{nome} {motivo}" if motivo in ("desabilitado", "não configurado") else f"{nome}: {motivo}")
        super().__init__("Sem IA agora: " + " · ".join(partes) if partes else "Sem IA agora: nenhum provedor na fila")


class ProvedorIA(ABC):
    """Interface que todos os provedores devem implementar."""

    id: str
    nome_exibicao: str
    categoria: str  # "credito_api" | "assinatura" | "gratuito_local"

    @abstractmethod
    async def responder(
        self,
        mensagens: list[dict[str, str]],
        *,
        sistema: str,
        max_tokens: int,
        json_schema: dict[str, Any] | None = None,
        timeout: float = 60,
    ) -> RespostaIA:
        """Envia mensagens ao provedor e devolve resposta padronizada."""
        raise NotImplementedError

    @abstractmethod
    async def verificar(self) -> StatusProvedor:
        """Verifica se o provedor está online e operacional."""
        raise NotImplementedError
