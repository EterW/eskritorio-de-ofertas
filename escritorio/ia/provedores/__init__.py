"""Pacote de provedores de IA do Escritório de Ofertas.

Ordem padrão de fallback (FASE 2):
1. Groq (crédito de API)
2. Cloudflare Workers AI (crédito de API)
3. Claude Code (assinatura pessoal do usuário)
4. Ollama (gratuito local, último recurso)

Privacidade: PII (e-mail, telefone, CPF, dados CRM) força uso do Ollama.
"""

from .base import (
    ProvedorIA,
    RespostaIA,
    StatusProvedor,
    ProvedorIndisponivel,
    LimiteAtingido,
    CreditoEsgotado,
    RespostaInvalida,
)
from .carteira import CarteiraCreditos
from .claude_code import ClaudeCodeProvedor
from .cloudflare import CloudflareProvedor
from .groq import GroqProvedor
from .ollama import OllamaProvedor
from .privacidade import avisar_pii_no_chat, contem_pii, filtrar_pii_para_log
from .roteador import RoteadorIA

__all__ = [
    # Base
    "ProvedorIA",
    "RespostaIA",
    "StatusProvedor",
    "ProvedorIndisponivel",
    "LimiteAtingido",
    "CreditoEsgotado",
    "RespostaInvalida",
    # Provedores
    "GroqProvedor",
    "CloudflareProvedor",
    "ClaudeCodeProvedor",
    "OllamaProvedor",
    # Carteira e Roteador (FASE 2)
    "CarteiraCreditos",
    "RoteadorIA",
    # Privacidade
    "contem_pii",
    "filtrar_pii_para_log",
    "avisar_pii_no_chat",
]

# Ordem padrão de fallback
ORDEM_PADRAO = ["groq", "cloudflare", "claude_code", "ollama"]

# Categorias para UI
CATEGORIAS = {
    "groq": "credito_api",
    "cloudflare": "credito_api",
    "claude_code": "assinatura",
    "ollama": "gratuito_local",
}
