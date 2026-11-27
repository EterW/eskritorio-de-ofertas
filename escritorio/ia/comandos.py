"""Comandos de troca de IA vindos do painel ou do chat.

Função pura: transforma texto em ``(comando, payload)`` para o orquestrador,
ou devolve uma mensagem de uso. Não toca em rede nem em banco.

Comandos aceitos no chat:
    /ia auto                    volta ao modo automático
    /ia <provedor>              fixa um provedor (modo manual)
    /ia ligar <provedor>        habilita
    /ia desligar <provedor>     desabilita
    /ia ordem groq ollama ...   nova ordem da fila
    /saldo <provedor> <valor>   corrige o saldo com o que você vê no site do provedor
    /limiar <provedor> <valor>  troca quando o saldo cair abaixo disso (use 10% para percentual)
"""

from __future__ import annotations

import math
import re
from typing import Any

PROVEDORES = ("groq", "cloudflare", "claude_code", "ollama")
APELIDOS = {
    "groq": "groq",
    "cloudflare": "cloudflare",
    "cf": "cloudflare",
    "claude": "claude_code",
    "claude_code": "claude_code",
    "claudecode": "claude_code",
    "ollama": "ollama",
    "local": "ollama",
}
COMANDOS_IA = ("ia_modo", "ia_fixar", "ia_ordem", "ia_habilitar", "ia_saldo_manual", "ia_limiar",
               "ia_responder_troca")
USO_IA = "Uso: /ia auto · /ia <groq|cloudflare|claude|ollama> · /ia ligar|desligar <provedor> · /ia ordem ..."


def provedor(nome: str) -> str | None:
    return APELIDOS.get(nome.strip().lower())


def _numero(texto: str) -> float | None:
    """Aceita 1200, 1.200 (milhar), 1.200,5 e 12,5."""
    t = texto.strip()
    try:
        if "," in t:
            valor = float(t.replace(".", "").replace(",", "."))
        elif re.fullmatch(r"\d{1,3}(\.\d{3})+", t):
            valor = float(t.replace(".", ""))
        else:
            valor = float(t)
    except ValueError:
        return None
    return valor if math.isfinite(valor) else None


def interpretar(texto: str) -> tuple[str, Any] | str:
    """``(comando, payload)`` ou uma mensagem de uso/erro (str)."""
    partes = texto.strip().split()
    if not partes:
        return USO_IA
    cabeca = partes[0].lower()
    args = partes[1:]

    if cabeca == "/ia":
        if not args:
            return USO_IA
        acao = args[0].lower()
        if acao in ("auto", "automatico", "automático"):
            return ("ia_modo", "automatico")
        if acao in ("ligar", "desligar"):
            pid = provedor(args[1]) if len(args) > 1 else None
            if pid is None:
                return f"Uso: /ia {acao} <groq|cloudflare|claude|ollama>"
            return ("ia_habilitar", {"provedor": pid, "habilitado": acao == "ligar"})
        if acao == "ordem":
            ids = [provedor(a) for a in args[1:]]
            if not ids or None in ids:
                return "Uso: /ia ordem groq cloudflare claude ollama"
            return ("ia_ordem", list(dict.fromkeys(i for i in ids if i)))
        pid = provedor(acao)
        if pid is None:
            return USO_IA
        return ("ia_fixar", pid)

    if cabeca == "/saldo":
        pid = provedor(args[0]) if args else None
        valor = _numero(args[1]) if len(args) > 1 else None
        if pid is None or valor is None or valor < 0:
            return "Uso: /saldo <groq|cloudflare|claude> <valor que aparece no site do provedor>"
        if pid == "ollama":
            return "O Ollama roda no seu PC e não tem saldo."
        return ("ia_saldo_manual", {"provedor": pid, "saldo": valor})

    if cabeca == "/limiar":
        pid = provedor(args[0]) if args else None
        bruto = args[1] if len(args) > 1 else ""
        percentual = bruto.endswith("%")
        valor = _numero(bruto.rstrip("%")) if bruto else None
        if pid is None or valor is None or valor < 0 or (percentual and valor > 100):
            return "Uso: /limiar <groq|cloudflare|claude> <valor> (ex.: 500 ou 10%)"
        if pid == "ollama":
            return "O Ollama roda no seu PC e não tem saldo nem limiar."
        return ("ia_limiar", {"provedor": pid, "valor": valor, "tipo": "percentual" if percentual else "unidades"})

    return USO_IA


def e_comando_ia(texto: str) -> bool:
    cabeca = texto.strip().split(maxsplit=1)[0].lower() if texto.strip() else ""
    return cabeca in ("/ia", "/saldo", "/limiar")
