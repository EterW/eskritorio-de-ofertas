"""Renderização headless da interface (para prints e testes de layout).

Uso:
    python -m escritorio.ui.prints            # gera relatorios/prints/layout_*.png

Desenha a janela inteira com um snapshot de exemplo, sem abrir janela e sem
orquestrador. Os dados de exemplo ficam marcados como SIMULADO onde cabe.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Any

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame  # noqa: E402

from . import tema  # noqa: E402
from .dashboard import (  # noqa: E402
    EstadoPainel,
    draw_chat_panel,
    draw_dashboard,
    draw_linha_tempo,
    draw_menu_ia,
    draw_pergunta_troca,
    draw_topbar,
    legenda_chat,
    rect_contador_topo,
)
from .barra import draw_ajuda, draw_barra_ferramentas  # noqa: E402
from .scene import CENA_RECORTE_Y, OfficeScene  # noqa: E402

AGORA_EXEMPLO = 1_800_000_000.0  # relógio fixo: prints iguais em toda execução

PASTA_PRINTS = Path(__file__).resolve().parents[2] / "relatorios" / "prints"

ROTULOS_ACOES = ["Coletar ofertas", "Plano do dia", "Relatório", "Enviar fila", "Novo alerta", "Registrar caixa"]


def contador_exemplo(*, atrasado: bool = False) -> dict[str, Any]:
    """Rodada no meio: coleta e filtragem feitas, validação andando, resto pendente."""
    from ..orquestrador.previsao import RodadaPipeline, montar_contador

    t = AGORA_EXEMPLO
    rodada = RodadaPipeline({"coleta": 130, "filtragem": 20, "validacao": 90, "score": 40, "analise_ia": 25},
                            inicio=t - 200)
    rodada.iniciar("coleta", t - 200)
    rodada.concluir("coleta", t - 70)
    rodada.iniciar("filtragem", t - 70)
    rodada.concluir("filtragem", t - 50)
    rodada.iniciar("validacao", t - (170 if atrasado else 25))
    if atrasado:
        rodada.motivo("validacao", "Meta Ads respondeu 429, nova tentativa em 30 s")
    return montar_contador(rodada, agora=t, primeira_pronta=False, pausado=False, proxima_rodada_em=None,
                           aviso_fonte="Sem fonte real: a 1ª oferta será SIMULADA")


def messenger_exemplo() -> dict[str, Any]:
    """Telegram no meio do assistente (token salvo, chats detectados); Discord ainda não conectado."""
    return {
        "connected": False, "enabled": True,
        "stats": {"PENDENTE": 1, "ENVIADA": 3, "FALHOU": 1, "BLOQUEADA": 1, "total": 6},
        "channels": [
            {"channel": "TELEGRAM", "configured": False, "token_presente": True, "chat_escolhido": False,
             "ultimo_envio": None, "ultimo_erro": ""},
            {"channel": "DISCORD", "configured": False, "token_presente": False, "ultimo_envio": None,
             "ultimo_erro": ""},
        ],
        "chats_detectados": [{"id": "123456789", "nome": "Dono do escritório", "tipo": "private"},
                             {"id": "-1001234567890", "nome": "Equipe ofertas", "tipo": "supergroup"}],
        "prefs": {"tipos": {"oferta_validada": True, "resumo_diario": True, "troca_ia": False,
                            "precisa_de_voce": True, "gasto_teto": True}, "hora_resumo": "20:00"},
        "recentes": [
            {"canal": "TELEGRAM", "estado": "PENDENTE", "texto": "Oferta validada: Mentoria carreira · score 89",
             "erro": "limite do Telegram (429), nova tentativa em 30 s", "tentativas": 1, "proxima": None},
            {"canal": "DISCORD", "estado": "FALHOU", "texto": "Resumo do dia", "erro": "webhook inválido ou apagado (404)",
             "tentativas": 1, "proxima": None},
            {"canal": "TELEGRAM", "estado": "BLOQUEADA", "texto": "Lead joao@...",
             "erro": "tem dado pessoal (e-mail, telefone, CPF ou CNPJ): não sai do PC", "tentativas": 0,
             "proxima": None},
            {"canal": "TELEGRAM", "estado": "ENVIADA", "texto": "Escritório de Ofertas conectado ✅", "erro": "",
             "tentativas": 1, "proxima": None},
        ],
    }


def snapshot_exemplo() -> dict[str, Any]:
    from ..orquestrador.agents import AGENT_DEFINITIONS, AGENT_POSITIONS, contar_agentes

    estados = ["TRABALHANDO", "TRABALHANDO", "REUNIÃO", "ESPERANDO APROVAÇÃO", "PARADO"]
    agentes = []
    for i, item in enumerate(AGENT_DEFINITIONS):
        x, y = AGENT_POSITIONS[item["id"]]
        agentes.append({**item, "status": estados[i % len(estados)], "paused": False, "x": x, "y": y,
                        "current_task": "", "last_action": ""})
    return {
        "agents": agentes,
        "counters": {**contar_agentes(agentes), "month_profit": 0.0},
        "cash": {"pocket": 200.0, "receivable": 0.0, "available": 200.0},
        "health": {"online": True, "message": "IA pronta: Ollama · qwen3:4b-instruct"},
        "state": "OPERATIVO",
        "monthly_goal": 2000.0,
        "ia": {
            "modo": "automatico", "fixado": None, "ultimo": "ollama", "ultimo_modelo": "qwen3:4b-instruct",
            "ultima_latencia_ms": 1800,
            "provedores": [
                {"id": "groq", "nome": "Groq", "categoria": "credito_api", "status": "desabilitado",
                 "motivo": "desabilitado", "controla_saldo": True, "saldo": 14400, "saldo_inicial": 14400,
                 "unidade": "req", "fonte_saldo": "estimado", "limiar": 5},
                {"id": "cloudflare", "nome": "Cloudflare", "categoria": "credito_api", "status": "desabilitado",
                 "motivo": "desabilitado", "controla_saldo": True, "saldo": 10000, "saldo_inicial": 10000,
                 "unidade": "neurons", "fonte_saldo": "estimado", "limiar": 5},
                {"id": "claude_code", "nome": "Claude Code", "categoria": "assinatura", "status": "desabilitado",
                 "motivo": "desabilitado", "controla_saldo": True, "saldo": 200, "saldo_inicial": 200,
                 "unidade": "req", "fonte_saldo": "estimado", "limiar": 5},
                {"id": "ollama", "nome": "Ollama", "categoria": "gratuito_local", "status": "ativo", "motivo": "",
                 "controla_saldo": False, "latencia_ms": 1800, "modelo": "qwen3:4b-instruct"},
            ],
        },
        "funil": None,
        "contador": contador_exemplo(),
        "pipeline": {
            "offers": [
                {"id": "o1", "name": "Mentoria carreira [SIMULADO]", "niche": "carreira", "price": 223.12,
                 "commission": 66.94, "score": 89, "status": "VALIDADA"},
                {"id": "o2", "name": "Curso de marketing digital para iniciantes completo [SIMULADO]",
                 "niche": "marketing", "price": 97.0, "commission": 29.1, "score": 87, "status": "ENCONTRADA"},
                {"id": "o3", "name": "App de meditação [SIMULADO]", "niche": "bem-estar", "price": 19.9,
                 "commission": 5.97, "score": 84, "status": "ENCONTRADA"},
            ],
        },
        "messenger": {
            "connected": False, "stats": {"PENDENTE": 0, "ENVIADA": 0, "FALHOU": 0},
            "channels": [{"channel": "telegram", "configured": False}, {"channel": "discord", "configured": False}],
        },
        "plan": {"day": "2026-11-26", "task_count": 11, "tasks": [{"status": "PENDENTE"}] * 11},
        "feed": [
            "Minerador → Verificador: 3 oferta(s) nova(s), melhor score 89",
            "Tendências → Minerador: O nicho carreira está aquecido.",
        ],
    }


def renderizar(snapshot: dict[str, Any] | None = None, *, aba: str = "visao",
               mensagens: list[dict[str, Any]] | None = None, menu_ia: bool = False,
               pergunta: dict[str, Any] | None = None,
               linha_tempo: bool = False, msg_secao: str = "telegram",
               ajuda: bool = False, pensando_s: float | None = None) -> tuple[pygame.Surface, tema.Quadro]:
    """Desenha a janela base 1280×800 e devolve (superfície, quadro)."""
    pygame.init()
    snapshot = snapshot or snapshot_exemplo()
    base = pygame.Surface((tema.LARGURA, tema.ALTURA))
    base.fill(tema.COR["fundo"])
    q = tema.Quadro()
    cena = OfficeScene()
    cena.relogio = lambda: datetime(2026, 11, 26, 14, 38)  # print sempre igual
    sup_cena = pygame.Surface((cena.width, cena.height))
    cena.draw(sup_cena, snapshot)
    base.blit(sup_cena, (0, tema.MAPA_Y), pygame.Rect(0, CENA_RECORTE_Y, tema.MAPA_W, tema.MAPA_H))
    draw_topbar(base, snapshot, q, agora=datetime(2026, 11, 26, 14, 38), agora_ts=AGORA_EXEMPLO,
                pensando_s=pensando_s)
    draw_dashboard(base, snapshot, q, EstadoPainel(aba=aba, msg_secao=msg_secao))
    draw_barra_ferramentas(base, q, desabilitados={"fila": "Conecte o Telegram ou o Discord."})
    mensagens = mensagens if mensagens is not None else [
        {"role": "user", "content": "me traga as 3 melhores ofertas de hoje"},
        {"role": "assistant", "content": "A melhor agora é Mentoria carreira (score 89), mas é simulada. "
                                         "Configure uma fonte real para eu buscar ofertas de verdade."},
    ]
    draw_chat_panel(base, mensagens, q=q, legenda=legenda_chat(snapshot), pending=pensando_s is not None,
                    pensando_s=pensando_s)
    entrada = pygame.Rect(tema.PAD, tema.CHAT_Y + 92, tema.MAPA_W - 2 * tema.PAD - 108, 40)
    tema.caixa(base, entrada, fundo="elevada", raio=6)
    tema.texto(base, None, "Peça algo ao Diretor (Enter envia)", (entrada.x + 12, entrada.y + 10), cor="texto_2")
    enviar = pygame.Rect(entrada.right + 8, entrada.y, 100, 40)
    tema.caixa(base, enviar, fundo="elevada", raio=6)
    tema.texto(base, None, "Enviar", (enviar.centerx, enviar.y + 10), alinhar="centro")
    if linha_tempo:
        draw_linha_tempo(base, snapshot.get("contador"), rect_contador_topo(snapshot), q, agora=AGORA_EXEMPLO)
    if menu_ia:
        draw_menu_ia(base, snapshot, q)
    draw_pergunta_troca(base, pergunta, q)
    if ajuda:
        draw_ajuda(base, q)
    return base, q


def salvar_prints(pasta: Path = PASTA_PRINTS) -> list[Path]:
    pasta.mkdir(parents=True, exist_ok=True)
    saidas: list[Path] = []
    base, _ = renderizar()
    caminho = pasta / "layout_1280.png"
    pygame.image.save(base, str(caminho))
    saidas.append(caminho)
    grande = pygame.transform.smoothscale(base, (1728, 1080))
    tela = pygame.Surface((1920, 1080))
    tela.fill(tema.COR["fundo"])
    tela.blit(grande, ((1920 - 1728) // 2, 0))
    caminho = pasta / "layout_1920.png"
    pygame.image.save(tela, str(caminho))
    saidas.append(caminho)
    for aba in ("ofertas", "funil", "ia", "mensageiro"):
        sup, _ = renderizar(aba=aba)
        caminho = pasta / f"layout_aba_{aba}.png"
        pygame.image.save(sup, str(caminho))
        saidas.append(caminho)
    saidas += salvar_prints_ia(pasta)
    saidas += salvar_prints_contador(pasta)
    saidas += salvar_prints_mensageiro(pasta)
    return saidas


def salvar_prints_mensageiro(pasta: Path = PASTA_PRINTS) -> list[Path]:
    """FASE F: assistente do Telegram (mensageiro.png) e as outras seções."""
    pasta.mkdir(parents=True, exist_ok=True)
    saidas: list[Path] = []
    snap = snapshot_exemplo()
    snap["messenger"] = messenger_exemplo()
    for secao, nome in (("telegram", "mensageiro.png"), ("discord", "mensageiro_discord.png"),
                        ("enviar", "mensageiro_enviar.png"), ("fila", "mensageiro_fila.png")):
        sup, _ = renderizar(snap, aba="mensageiro", msg_secao=secao)
        saidas.append(pasta / nome)
        pygame.image.save(sup, str(saidas[-1]))
    return saidas


def salvar_prints_contador(pasta: Path = PASTA_PRINTS) -> list[Path]:
    """FASE E: contador com a linha do tempo aberta (normal e atrasado)."""
    pasta.mkdir(parents=True, exist_ok=True)
    saidas: list[Path] = []
    sup, _ = renderizar(linha_tempo=True)
    saidas.append(pasta / "contador.png")
    pygame.image.save(sup, str(saidas[-1]))
    snap = snapshot_exemplo()
    snap["contador"] = contador_exemplo(atrasado=True)
    sup, _ = renderizar(snap, linha_tempo=True)
    saidas.append(pasta / "contador_atrasado.png")
    pygame.image.save(sup, str(saidas[-1]))
    return saidas


PERGUNTA_EXEMPLO = {
    "de": "groq", "para": "ollama", "motivo": "limite atingido, volta em 52 s", "texto": "oi",
    "pergunta": "Groq não respondeu (limite atingido, volta em 52 s). Trocar para Ollama e repetir o pedido?",
}


def salvar_prints_ia(pasta: Path = PASTA_PRINTS) -> list[Path]:
    """FASE D: menu rápido do chip, painel completo em modo manual e a pergunta de troca."""
    pasta.mkdir(parents=True, exist_ok=True)
    saidas: list[Path] = []
    sup, _ = renderizar(menu_ia=True)
    saidas.append(pasta / "ia_menu_rapido.png")
    pygame.image.save(sup, str(saidas[-1]))
    snap = snapshot_exemplo()
    snap["ia"]["modo"], snap["ia"]["fixado"] = "manual", "ollama"
    sup, _ = renderizar(snap, aba="ia")
    saidas.append(pasta / "ia_painel_manual.png")
    pygame.image.save(sup, str(saidas[-1]))
    sup, _ = renderizar(snap, pergunta=PERGUNTA_EXEMPLO)
    saidas.append(pasta / "ia_pergunta_troca.png")
    pygame.image.save(sup, str(saidas[-1]))
    return saidas


def salvar_prints_agentes(pasta: Path = PASTA_PRINTS) -> list[Path]:
    """agentes.png (cena ampliada) e 4 quadros de uma conversa com caminhada real."""
    from .vida import VidaEscritorio

    pasta.mkdir(parents=True, exist_ok=True)
    pygame.init()
    snap = snapshot_exemplo()
    for agente in snap["agents"]:  # todos livres para a conversa poder acontecer
        if agente["id"] in ("minerador", "verificador"):
            agente["status"] = "TRABALHANDO"
    cena = OfficeScene()
    sup = pygame.Surface((cena.width, cena.height))
    vida = VidaEscritorio()
    vida.sincronizar(snap["agents"])
    vida.atualizar(0.016, agora=200.0)
    for _ in range(600):  # deixa cada um chegar ao lugar do seu estado
        vida.atualizar(1 / 30, agora=None)
    vida.iniciar_conversa("minerador", "verificador", [
        ("minerador", "A melhor oferta agora é Mentoria carreira (ainda simulada)."),
        ("verificador", "Score 89? Vou checar página e golpe antes de seguir."),
    ], resumo="Minerador → Verificador: melhor oferta")
    saidas: list[Path] = []
    for passo in range(1, 900):
        vida.atualizar(1 / 30)
        alvos = {20: 1, 70: 2, 140: 3, 260: 4}
        if passo in alvos:
            cena.draw(sup, snap, vida=vida, agora=passo / 30)
            caminho = pasta / f"agentes_andando_{alvos[passo]}.png"
            recorte = sup.subsurface(pygame.Rect(40, 200, 620, 360)).copy()
            pygame.image.save(pygame.transform.scale(recorte, (1240, 720)), str(caminho))
            saidas.append(caminho)
        if passo > 260:
            break
    cena.draw(sup, snap, vida=vida, agora=10.0)
    recorte = sup.subsurface(pygame.Rect(60, 220, 520, 330)).copy()
    caminho = pasta / "agentes.png"
    pygame.image.save(pygame.transform.scale(recorte, (1040, 660)), str(caminho))
    saidas.append(caminho)
    return saidas


if __name__ == "__main__":
    for caminho in [*salvar_prints(), *salvar_prints_agentes()]:
        print(caminho)
