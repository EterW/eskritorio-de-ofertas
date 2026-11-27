"""Comandos de CRM para o chat do Diretor."""

from __future__ import annotations


from escritorio.dados.repository import Repository
from escritorio.dados.models import Lead


def processar_comando_crm(repository: Repository, texto: str) -> str:
    """Processa comandos /lead e /funil."""
    parts = texto.strip().split()
    if not parts:
        return "Comando vazio."

    cmd = parts[0].lower()

    if cmd == "/lead":
        return _processar_lead(repository, parts[1:])
    elif cmd == "/funil":
        return _processar_funil(repository)
    else:
        return f"Comando CRM desconhecido: {cmd}. Use /lead ou /funil."


def _processar_lead(repository: Repository, args: list[str]) -> str:
    if not args:
        return "Uso: /lead novo <nome> [contato] [origem] [produto] [ticket] | /lead mover <id> <etapa> | /lead apagar <id>"

    subcmd = args[0].lower()

    if subcmd == "novo":
        return _lead_novo(repository, args[1:])
    elif subcmd == "mover":
        return _lead_mover(repository, args[1:])
    elif subcmd == "apagar":
        return _lead_apagar(repository, args[1:])
    elif subcmd == "listar":
        return _lead_listar(repository, args[1:])
    else:
        return f"Subcomando desconhecido: {subcmd}. Use: novo, mover, apagar, listar"


def _lead_novo(repository: Repository, args: list[str]) -> str:
    """Cria novo lead: /lead novo "Nome" [contato] [origem] [produto] [ticket]"""
    if not args:
        return "Erro: nome é obrigatório. Ex: /lead novo \"João Silva\" \"11999999999\" meta_ads \"Curso Inglês\" 197"

    # Parse simples: primeiro argumento entre aspas é o nome
    import shlex
    try:
        parsed = shlex.split(" ".join(args))
    except ValueError:
        parsed = args

    if not parsed:
        return "Erro: nome é obrigatório."

    nome = parsed[0]
    contato = parsed[1] if len(parsed) > 1 else ""
    origem = parsed[2] if len(parsed) > 2 else ""
    produto = parsed[3] if len(parsed) > 3 else ""
    ticket = 0.0
    if len(parsed) > 4:
        try:
            ticket = float(parsed[4].replace(",", "."))
        except ValueError:
            pass

    lead = Lead(
        nome=nome,
        contato=contato,
        origem=origem,
        produto=produto,
        ticket=ticket,
        etapa="NOVO",
        consentimento=False,
    )
    created = repository.create_lead(lead)
    return f"✅ Lead #{created.id} criado: {nome} (NOVO)"


def _lead_mover(repository: Repository, args: list[str]) -> str:
    """Move lead de etapa: /lead mover <id> <etapa>"""
    if len(args) < 2:
        return "Uso: /lead mover <id> <etapa>. Etapas: NOVO, QUALIFICADO, CALL_MARCADA, COMPARECEU, PROPOSTA, GANHO, PERDIDO"

    try:
        lead_id = int(args[0])
    except ValueError:
        return "ID inválido."

    etapa = args[1].upper()
    etapas_validas = ["NOVO", "QUALIFICADO", "CALL_MARCADA", "COMPARECEU", "PROPOSTA", "GANHO", "PERDIDO"]
    if etapa not in etapas_validas:
        return f"Etapa inválida. Use: {', '.join(etapas_validas)}"

    lead = repository.update_lead(lead_id, etapa=etapa)
    if not lead:
        return f"Lead #{lead_id} não encontrado."

    return f"✅ Lead #{lead_id} movido para {etapa}"


def _lead_apagar(repository: Repository, args: list[str]) -> str:
    """Apaga lead (LGPD): /lead apagar <id>"""
    if not args:
        return "Uso: /lead apagar <id>"

    try:
        lead_id = int(args[0])
    except ValueError:
        return "ID inválido."

    if repository.delete_lead(lead_id):
        return f"✅ Lead #{lead_id} e suas interações removidos (LGPD)."
    else:
        return f"Lead #{lead_id} não encontrado."


def _lead_listar(repository: Repository, args: list[str]) -> str:
    """Lista leads: /lead listar [etapa]"""
    etapa = args[0].upper() if args else None
    leads = repository.list_leads(etapa=etapa, limit=20)

    if not leads:
        return "Nenhum lead encontrado."

    lines = ["📋 LEADS:"]
    for lead in leads:
        lines.append(f"  #{lead.id} | {lead.nome} | {lead.etapa} | {lead.produto} | R$ {lead.ticket:.2f} | {lead.origem}")
    return "\n".join(lines)


def _processar_funil(repository: Repository) -> str:
    """Mostra resumo do funil: /funil"""
    resumo = repository.get_funil_resumo()

    lines = ["📊 FUNIL DE VENDAS"]
    lines.append(f"Total de leads: {resumo['total_leads']}")
    lines.append("")
    lines.append("Por etapa:")
    for etapa, count in resumo["por_etapa"].items():
        lines.append(f"  {etapa}: {count}")

    lines.append("")
    lines.append("Taxas de conversão entre etapas:")
    for transicao, taxa in resumo["taxas_conversao"].items():
        lines.append(f"  {transicao}: {taxa}%")

    return "\n".join(lines)
