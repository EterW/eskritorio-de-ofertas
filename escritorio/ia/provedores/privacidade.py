"""Detecção de PII (dados pessoais) para roteamento seguro.

Regra: Tarefas com PII vão SOMENTE para o Ollama (local).
Provedores de nuvem (Groq, Cloudflare, Claude Code) são opt-in e
não devem receber dados sensíveis.
"""

from __future__ import annotations

import re


# Padrões de PII brasileiros
EMAIL_REGEX = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b")
TELEFONE_BR_REGEX = re.compile(
    r"(?:\+55\s?)?(?:\(?\d{2}\)?\s?)?(?:9\s?)?\d{4}[-\s]?\d{4}"
)
CPF_REGEX = re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b")
CNPJ_REGEX = re.compile(r"\b\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}\b")


# Palavras-chave que indicam dados do CRM
CRM_KEYWORDS = {
    "lead", "cliente", "contato", "nome completo", "endereço", "bairro", "cidade",
    "estado", "cep", "rg", "cnh", "passaporte", "data de nascimento",
    "profissão", "empresa", "cargo", "salário", "renda", "score",
    "histórico", "anotação", "observação", "telefone", "celular", "whatsapp",
    "email", "e-mail", "linkedin", "instagram", "facebook",
}


def contem_pii(mensagens: list[dict[str, str]]) -> bool:
    """Detecta se há PII nas mensagens (e-mail, telefone BR, CPF, CNPJ, CRM).

    Args:
        mensagens: Lista de dicts com chaves 'role' e 'content'.

    Returns:
        True se encontrou PII, False caso contrário.
    """
    texto_completo = " ".join(m.get("content", "") for m in mensagens)
    texto_lower = texto_completo.lower()

    # 1. Padrões regex explícitos
    if EMAIL_REGEX.search(texto_completo):
        return True
    if TELEFONE_BR_REGEX.search(texto_completo):
        return True
    if CPF_REGEX.search(texto_completo):
        return True
    if CNPJ_REGEX.search(texto_completo):
        return True

    # 2. Palavras-chave de CRM (contexto de dados sensíveis)
    for kw in CRM_KEYWORDS:
        if kw in texto_lower:
            # Verifica se parece ser um valor real, não só a palavra-chave
            # Ex: "qual o email do lead?" -> não é PII
            # Ex: "email do lead: joao@email.com" -> é PII
            # Heurística simples: se a palavra-chave aparece perto de : ou = ou vírgula
            import re as _re
            pattern = _re.compile(rf"{_re.escape(kw)}[:=,\s]\s*\S", _re.IGNORECASE)
            if pattern.search(texto_completo):
                return True

    return False


def filtrar_pii_para_log(mensagens: list[dict[str, str]]) -> list[dict[str, str]]:
    """Retorna cópia das mensagens com PII mascarada para logs seguros."""
    resultado = []
    for m in mensagens:
        content = m.get("content", "")
        # Mascara e-mails
        content = EMAIL_REGEX.sub("[EMAIL]", content)
        # Mascara telefones
        content = TELEFONE_BR_REGEX.sub("[TELEFONE]", content)
        # Mascara CPF
        content = CPF_REGEX.sub("[CPF]", content)
        # Mascara CNPJ
        content = CNPJ_REGEX.sub("[CNPJ]", content)
        resultado.append({"role": m.get("role", ""), "content": content})
    return resultado


def avisar_pii_no_chat(provedor_alvo: str) -> str:
    """Gera mensagem de aviso quando PII for detectada e provedor não for Ollama."""
    if provedor_alvo == "ollama":
        return ""
    return (
        f"⚠️ Atenção: Dados pessoais detectados (e-mail, telefone, CPF, dados de CRM). "
        f"A tarefa foi forçada para o Ollama (local). "
        f"Provedores de nuvem ({provedor_alvo}) não recebem PII."
    )
