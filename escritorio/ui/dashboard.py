"""Topo, painel direito (abas), chat do Diretor, toast e tooltip.

Tudo é alimentado só pelo ``snapshot`` do orquestrador. Quando não há dado,
o painel mostra "—" e diz como conseguir o dado. Nunca inventa número.
Cores, fontes e medidas vêm de ``tema``.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import pygame

from ..orquestrador.previsao import mmss
from .barra import icone, spinner

from .tema import (
    ABAS_H,
    ACOES_H,
    ACOES_Y,
    ALTURA,
    CHAT_H,
    CHAT_Y,
    COR,
    LARGURA,
    MAPA_W,
    MAPA_Y,
    PAD,
    PAINEL_W,
    RAIO,
    PAINEL_X,
    TAM_DADO,
    TAM_PEQ,
    TAM_SUB,
    TAM_TIT,
    TOPO_H,
    G,
    Quadro,
    barra,
    caixa,
    com_regiao,
    dinheiro,
    fonte,
    numero,
    ponto,
    quebrar_linhas,
    separador,
    texto,
)

ABAS: list[tuple[str, str]] = [
    ("visao", "Resumo"),
    ("ofertas", "Ofertas"),
    ("funil", "Funil"),
    ("ia", "IA"),
    ("mensageiro", "Mensageiro"),
]
ICONE_ABA = {"visao": "resumo", "ofertas": "etiqueta", "funil": "funil", "ia": "chip", "mensageiro": "balao"}
ICONE_W = 20  # ícone (14 px) + respiro antes do rótulo

X0 = PAINEL_X + PAD          # borda esquerda do conteúdo do painel
X1 = LARGURA - PAD           # borda direita
LARG = X1 - X0               # 328
CONTEUDO_Y = 44 + ABAS_H     # topo do conteúdo das abas
SELO_SIMULADO = "[SIMULADO]"

STATUS_IA_COR = {
    "ativo": "sucesso",
    "pronto": "sucesso",
    "reserva": "alerta",
    "cooldown": "alerta",
    "esgotado": "erro",
    "offline": "erro",
    "desabilitado": "texto_2",
}
STATUS_IA_TEXTO = {
    "ativo": "Ativo",
    "pronto": "Pronto",
    "reserva": "Reserva",
    "cooldown": "Cooldown",
    "esgotado": "Esgotado",
    "offline": "Offline",
    "desabilitado": "Desabilitado",
}
CATEGORIA_TEXTO = {"credito_api": "Crédito API", "assinatura": "Assinatura", "gratuito_local": "Gratuito"}
NOME_IA = {"groq": "Groq", "cloudflare": "Cloudflare", "claude_code": "Claude Code", "ollama": "Ollama"}
UNIDADE_TEXTO = {"requisicoes": "req", "requisições": "req"}


@dataclass
class EstadoPainel:
    """Estado de navegação do painel (fica na UI, não no orquestrador)."""

    aba: str = "visao"
    oferta_id: str | None = None
    scroll_ofertas: int = 0
    mostrar_simuladas: bool | None = None  # None = automático
    menu_ia: bool = False  # menu rápido aberto pelo chip de IA no topo
    linha_tempo: bool = False  # etapas da análise abertas pelo contador do topo
    msg_secao: str = "telegram"  # seção da aba Mensageiro
    extras: dict[str, Any] = field(default_factory=dict)


# ===================================================================== utilidades

def eh_simulada(oferta: dict[str, Any]) -> bool:
    return SELO_SIMULADO in str(oferta.get("name", ""))


def nome_limpo(oferta: dict[str, Any]) -> str:
    return str(oferta.get("name", "—")).replace(SELO_SIMULADO, "").strip()


def ofertas_visiveis(snapshot: dict[str, Any], estado: EstadoPainel) -> tuple[list[dict[str, Any]], bool, bool]:
    """Devolve (ofertas_para_exibir, mostrar_simuladas, existe_real)."""
    ofertas = list((snapshot.get("pipeline") or {}).get("offers") or [])
    existe_real = any(not eh_simulada(o) for o in ofertas)
    mostrar = estado.mostrar_simuladas if estado.mostrar_simuladas is not None else not existe_real
    if not mostrar:
        ofertas = [o for o in ofertas if not eh_simulada(o)]
    return ofertas, mostrar, existe_real


def _selo(sup: pygame.Surface, q: Quadro | None, simulada: bool, pos: tuple[int, int]) -> int:
    rotulo = "SIMULADO" if simulada else "REAL"
    cor = "alerta" if simulada else "sucesso"
    f = fonte(TAM_PEQ, negrito=True)
    w = f.size(rotulo)[0] + 2 * G
    rect = pygame.Rect(pos[0], pos[1], w, 16)
    pygame.draw.rect(sup, COR["elevada"], rect, border_radius=4)
    pygame.draw.rect(sup, COR[cor], rect, width=1, border_radius=4)
    texto(sup, q, rotulo, (rect.x + G, rect.y), cor=cor, tam=TAM_PEQ, negrito=True)
    return w


def _linha_valor(sup: pygame.Surface, q: Quadro | None, y: int, rotulo: str, valor: str,
                 *, cor: str = "texto", x0: int = X0 + PAD, x1: int = X1 - PAD) -> int:
    texto(sup, q, rotulo, (x0, y), cor="texto_2", tam=TAM_DADO, largura_max=(x1 - x0) // 2)
    texto(sup, q, valor, (x1, y), cor=cor, tam=TAM_DADO, negrito=True, alinhar="dir",
          largura_max=(x1 - x0) // 2 - G)
    return y + 22


def _cartao(sup: pygame.Surface, q: Quadro | None, y: int, altura: int, titulo: str,
            *, acao: str | None = None, dado: Any = None) -> int:
    rect = pygame.Rect(X0, y, LARG, altura)
    caixa(sup, rect, fundo="elevada")
    texto(sup, q, titulo.upper(), (X0 + PAD, y + 10), cor="texto_2", tam=TAM_PEQ, negrito=True)
    if acao and q is not None:
        q.clicavel(rect, acao, dado)
    return y + 32


def _vazio(sup: pygame.Surface, q: Quadro | None, y: int, titulo: str, linhas: list[str]) -> int:
    f = fonte(TAM_DADO)
    quebradas: list[str] = []
    for linha in linhas:
        quebradas.extend(quebrar_linhas(f, linha, LARG - 2 * PAD))
    altura = 44 + 18 * len(quebradas) + 8
    rect = pygame.Rect(X0, y, LARG, altura)
    caixa(sup, rect, fundo="elevada")
    texto(sup, q, titulo, (X0 + PAD, y + 12), cor="texto", tam=TAM_DADO, negrito=True, largura_max=LARG - 2 * PAD)
    yy = y + 38
    for linha in quebradas:
        texto(sup, q, linha, (X0 + PAD, yy), cor="texto_2", tam=TAM_DADO)
        yy += 18
    return y + altura + 3 * G


# ===================================================================== topo

def _status_geral(snapshot: dict[str, Any]) -> tuple[str, str, str]:
    """(rótulo, cor, motivo)"""
    health = snapshot.get("health") or {}
    contadores = snapshot.get("counters") or {}
    aguardando = int(contadores.get("waiting_agents", 0))
    agentes = snapshot.get("agents") or []
    if agentes and all(a.get("paused") for a in agentes):
        return "Parado", "erro", "Todos os agentes estão pausados."
    if not health.get("online"):
        return "Atenção", "alerta", str(health.get("message") or "IA ainda não verificada.")
    if aguardando:
        return "Atenção", "alerta", f"{aguardando} agente(s) aguardando sua aprovação."
    return "Operando", "sucesso", str(health.get("message") or "Tudo funcionando.")


def _texto_chip_ia(snapshot: dict[str, Any]) -> tuple[str, str]:
    ia = snapshot.get("ia") or {}
    health = snapshot.get("health") or {}
    modo = "manual" if ia.get("modo") == "manual" else "auto"
    ultimo = ia.get("ultimo")
    if ultimo:
        lat = ia.get("ultima_latencia_ms") or 0
        lat_txt = f"{lat / 1000:.1f} s".replace(".", ",") if lat >= 1000 else f"{int(lat)} ms"
        return f"{NOME_IA.get(ultimo, ultimo)} · {lat_txt} · {modo}", "sucesso"
    for p in ia.get("provedores") or []:
        if p.get("status") in ("pronto", "ativo"):
            return f"{NOME_IA.get(p['id'], p['id'])} · pronto · {modo}", "sucesso"
    if health.get("online"):
        return f"IA pronta · {modo}", "sucesso"
    return f"Sem IA · {modo}", "erro"


def _rects_topo(snapshot: dict[str, Any],
                agora: datetime | None = None) -> tuple[pygame.Rect, pygame.Rect, pygame.Rect]:
    """(relógio, chip 'precisam de você', chip de IA). Usado no desenho e no menu rápido."""
    meio = TOPO_H // 2
    hora = (agora or datetime.now()).strftime("%H:%M")
    f = fonte(TAM_DADO)
    wh = f.size(hora)[0]
    relogio = pygame.Rect(LARGURA - PAD - wh, meio - 9, wh, f.get_height())
    aguardando = int((snapshot.get("counters") or {}).get("waiting_agents", 0)) + int((snapshot.get("squads") or {}).get("esperando", 0))
    w = fonte(TAM_DADO, negrito=True).size(f"Precisam de você: {aguardando}")[0] + 4 * G
    chip = pygame.Rect(relogio.x - 4 * G - w, meio - 13, w, 26)
    rotulo_ia, _ = _texto_chip_ia(snapshot)
    # Largura que cabe tanto o estado normal quanto "Nome · pensando 99 s" (o chip não pula).
    pensando = f"{rotulo_ia.split(' · ')[0]} · pensando 99 s"
    w2 = min(max(f.size(rotulo_ia)[0], f.size(pensando)[0]) + 8 * G + 14, 314)
    chip_ia = pygame.Rect(chip.x - 3 * G - w2, meio - 13, w2, 26)
    return relogio, chip, chip_ia


def rect_contador_topo(snapshot: dict[str, Any]) -> pygame.Rect:
    """Posição do contador "1ª oferta em" (depois do título e do status geral)."""
    titulo_w = fonte(TAM_SUB, titulo=True).size("Escritório de Ofertas")[0]
    rotulo, _, _ = _status_geral(snapshot)
    status_right = PAD + titulo_w + 6 * G + 14 + fonte(TAM_DADO, negrito=True).size(rotulo)[0]
    return rect_contador(PAD + titulo_w, status_right)


def draw_topbar(sup: pygame.Surface, snapshot: dict[str, Any], q: Quadro | None = None,
                *, agora: datetime | None = None, agora_ts: float | None = None,
                pensando_s: float | None = None) -> None:
    def desenhar() -> None:
        pygame.draw.rect(sup, COR["superficie"], (0, 0, LARGURA, TOPO_H))
        separador(sup, 0, LARGURA, TOPO_H - 1)
        meio = TOPO_H // 2
        r = texto(sup, q, "Escritório de Ofertas", (PAD, meio - 11), cor="texto", tam=TAM_SUB, titulo=True)

        rotulo, cor, motivo = _status_geral(snapshot)
        x = r.right + 6 * G
        ponto(sup, (x + 4, meio), cor, 4)
        rs = texto(sup, q, rotulo, (x + 14, meio - 9), cor=cor, tam=TAM_DADO, negrito=True)
        if q is not None:
            q.tooltip(pygame.Rect(x, rs.y, rs.right - x, rs.height), motivo)
        _desenhar_contador(sup, q, rect_contador_topo(snapshot), snapshot.get("contador"),
                           agora_ts if agora_ts is not None else time.time())

        # Da direita para a esquerda: relógio, "precisam de você", chip de IA.
        hora = (agora or datetime.now()).strftime("%H:%M")
        rr = texto(sup, q, hora, (LARGURA - PAD, meio - 9), cor="texto_2", tam=TAM_DADO, alinhar="dir")

        aguardando = int((snapshot.get("counters") or {}).get("waiting_agents", 0)) + int((snapshot.get("squads") or {}).get("esperando", 0))
        rotulo_ag = f"Precisam de você: {aguardando}"
        f = fonte(TAM_DADO, negrito=True)
        w = f.size(rotulo_ag)[0] + 4 * G
        chip = pygame.Rect(rr.x - 4 * G - w, meio - 13, w, 26)
        caixa(sup, chip, fundo="elevada", borda="alerta" if aguardando else "borda", raio=13)
        texto(sup, q, rotulo_ag, (chip.centerx, meio - 9), cor="alerta" if aguardando else "texto_2",
              tam=TAM_DADO, negrito=True, alinhar="centro")
        if q is not None:
            q.clicavel(chip, "aba", "visao")
            q.tooltip(chip, "Agentes esperando sua aprovação. Clique para ver o resumo.")

        rotulo_ia, cor_ia = _texto_chip_ia(snapshot)
        chip_ia = _rects_topo(snapshot, agora)[2]
        if pensando_s is not None:
            # A IA está trabalhando agora: borda acesa, indicador girando e segundos correndo.
            rotulo_ia = f"{rotulo_ia.split(' · ')[0]} · pensando {int(pensando_s)} s"
            caixa(sup, chip_ia, fundo="elevada", borda="destaque", raio=13)
            spinner(sup, (chip_ia.x + 14, meio), pensando_s, raio=5)
        else:
            caixa(sup, chip_ia, fundo="elevada", borda="borda", raio=13)
            ponto(sup, (chip_ia.x + 14, meio), cor_ia, 4)
        texto(sup, q, rotulo_ia, (chip_ia.x + 24, meio - 9), cor="texto", tam=TAM_DADO,
              largura_max=chip_ia.width - 46)
        cx = chip_ia.right - 14  # setinha de menu
        pygame.draw.polygon(sup, COR["texto_2"], [(cx - 4, meio - 2), (cx + 4, meio - 2), (cx, meio + 3)])
        if q is not None:
            q.clicavel(chip_ia, "menu_ia", None)
            q.tooltip(chip_ia, "IA em uso agora. Clique para trocar (Ctrl+I abre o painel completo).")

    com_regiao(q, "topo", desenhar)


# ===================================================================== abas

def _larguras_abas() -> list[int]:
    """Largura de cada aba proporcional ao texto (todas cabem sem cortar)."""
    f = fonte(TAM_DADO, negrito=True)
    medidas = [f.size(rotulo)[0] + 2 * G + ICONE_W for _, rotulo in ABAS]
    sobra = PAINEL_W - sum(medidas)
    extra, resto = divmod(max(0, sobra), len(ABAS))
    larguras = [m + extra for m in medidas]
    larguras[-1] += resto
    return larguras


def _draw_abas(sup: pygame.Surface, q: Quadro | None, estado: EstadoPainel) -> None:
    y = TOPO_H
    pygame.draw.rect(sup, COR["superficie"], (PAINEL_X, y, PAINEL_W, ABAS_H))
    x = PAINEL_X
    for (chave, rotulo), largura in zip(ABAS, _larguras_abas(), strict=True):
        rect = pygame.Rect(x, y, largura, ABAS_H)
        ativa = estado.aba == chave
        if ativa:
            pygame.draw.rect(sup, COR["elevada"], rect.inflate(-2, -4).move(0, 1), border_radius=6)
        f = fonte(TAM_DADO, negrito=True)
        conteudo_w = ICONE_W + f.size(rotulo)[0]
        x_ini = rect.centerx - conteudo_w // 2
        cor_aba = COR["destaque"] if ativa else COR["texto_2"]
        icone(sup, ICONE_ABA.get(chave, "resumo"), (x_ini + 7, rect.centery), cor_aba)
        texto(sup, q, rotulo, (x_ini + ICONE_W, y + 9), cor="texto" if ativa else "texto_2",
              tam=TAM_DADO, negrito=True, largura_max=largura - ICONE_W - G)
        if ativa:
            pygame.draw.rect(sup, COR["destaque"], (rect.x + G, rect.bottom - 2, rect.width - 2 * G, 2))
        if q is not None:
            q.clicavel(rect, "aba", chave)
        x += largura
    separador(sup, PAINEL_X, LARGURA, y + ABAS_H - 1)


def _aba_visao(sup: pygame.Surface, q: Quadro | None, snapshot: dict[str, Any], estado: EstadoPainel) -> None:
    y = CONTEUDO_Y + PAD
    caixa_ = snapshot.get("cash") or {}
    contadores = snapshot.get("counters") or {}

    # Caixa e meta
    y0 = y
    y = _cartao(sup, q, y, 156, "Caixa")
    y = _linha_valor(sup, q, y, "Disponível", dinheiro(caixa_.get("available")), cor="sucesso")
    y = _linha_valor(sup, q, y, "A receber", dinheiro(caixa_.get("receivable")), cor="alerta")
    y = _linha_valor(sup, q, y, "Do bolso", dinheiro(caixa_.get("pocket")))
    meta = float(snapshot.get("monthly_goal") or 0)
    lucro = contadores.get("month_profit")
    pct = int(max(0, min(100, (float(lucro or 0) / meta) * 100))) if meta else 0
    texto(sup, q, f"Meta do mês: {dinheiro(lucro)} de {dinheiro(meta)}", (X0 + PAD, y + 2),
          cor="texto_2", tam=TAM_PEQ, largura_max=LARG - 2 * PAD - 40)
    texto(sup, q, f"{pct}%", (X1 - PAD, y + 2), cor="texto", tam=TAM_PEQ, negrito=True, alinhar="dir")
    barra(sup, pygame.Rect(X0 + PAD, y + 22, LARG - 2 * PAD, 6), float(lucro or 0), meta or 1, cor="sucesso")
    y = y0 + 156 + 3 * G

    # Mídia
    funil = snapshot.get("funil")
    y0 = y
    y = _cartao(sup, q, y, 100, "Mídia · últimos 7 dias", acao="aba", dado="funil")
    if funil:
        y = _linha_valor(sup, q, y, "Gasto hoje", dinheiro(funil.get("gasto_hoje")))
        cpa = funil.get("cpa")
        roas = funil.get("roas")
        texto(sup, q, "CPA", (X0 + PAD, y), cor="texto_2")
        texto(sup, q, dinheiro(cpa), (X0 + PAD + 40, y), cor="texto", negrito=True, largura_max=110)
        texto(sup, q, "ROAS", (X0 + LARG // 2 + G, y), cor="texto_2")
        texto(sup, q, numero(roas, 2) if roas is not None else "—", (X1 - PAD, y), cor="texto",
              negrito=True, alinhar="dir")
    else:
        texto(sup, q, "Gasto, CPA e ROAS: —", (X0 + PAD, y), cor="texto")
        texto(sup, q, "Importe o CSV do Gerenciador de Anúncios.", (X0 + PAD, y + 22), cor="texto_2",
              tam=TAM_PEQ, largura_max=LARG - 2 * PAD)
    y = y0 + 100 + 3 * G

    # Melhor oferta
    ofertas, _, _ = ofertas_visiveis(snapshot, estado)
    y0 = y
    y = _cartao(sup, q, y, 92, "Melhor oferta", acao="aba", dado="ofertas")
    if ofertas:
        melhor = max(ofertas, key=lambda o: o.get("score", 0))
        _selo(sup, q, eh_simulada(melhor), (X1 - PAD - 70, y0 + 8))
        texto(sup, q, nome_limpo(melhor), (X0 + PAD, y), cor="texto", negrito=True, largura_max=LARG - 2 * PAD)
        texto(sup, q, f"score {int(melhor.get('score', 0))} · {dinheiro(melhor.get('price'))} · "
                      f"{str(melhor.get('status', '—')).lower()}",
              (X0 + PAD, y + 22), cor="texto_2", tam=TAM_DADO, largura_max=LARG - 2 * PAD)
    else:
        texto(sup, q, "Nenhuma oferta ainda. Clique em Coletar.", (X0 + PAD, y), cor="texto_2",
              largura_max=LARG - 2 * PAD)
    y = y0 + 92 + 3 * G

    # Agentes
    y0 = y
    rh = snapshot.get("rh") or {}
    altura_eq = 112 if rh else 84
    y = _cartao(sup, q, y, altura_eq, "Equipe")
    if rh:
        texto(sup, q, f"{rh.get('equipe', 0)}/{rh.get('max', 0)} pessoas", (X1 - PAD, y - 22), cor="texto_2",
              tam=TAM_PEQ, alinhar="dir",
              tooltip="Pessoas no escritório / mesas disponíveis. O RH contrata quando a fila cresce "
                      "e aceita demissões por esgotamento ou falta de trabalho. /rh para detalhes.")
    colunas = [
        ("ativos", contadores.get("active_agents", 0), "sucesso"),
        ("aguardando você", contadores.get("waiting_agents", 0), "alerta"),
        ("parados", contadores.get("stopped_agents", 0), "texto_2"),
    ]
    larg_col = (LARG - 2 * PAD) // 3
    for i, (rotulo, valor, cor) in enumerate(colunas):
        cx = X0 + PAD + i * larg_col
        texto(sup, q, str(valor), (cx, y - 4), cor=cor, tam=TAM_TIT, negrito=True)
        texto(sup, q, rotulo, (cx, y + 22), cor="texto_2", tam=TAM_PEQ, largura_max=larg_col - G)
    if rh:
        clima = str(rh.get("clima", ""))
        cor_clima = {"tranquilo": "sucesso", "puxado": "alerta", "no limite": "erro"}.get(clima, "texto_2")
        ry = y + 42
        ponto(sup, (X0 + PAD + 4, ry + 8), cor_clima, 4)
        texto(sup, q, f"Clima {clima} · fila de {numero(rh.get('minutos_de_fila'), 1)} min de trabalho",
              (X0 + PAD + 14, ry), cor="texto", tam=TAM_PEQ + 1, largura_max=LARG - 2 * PAD - 14)
        eventos = rh.get("eventos") or []
        if eventos:
            ev = eventos[0]
            texto(sup, q, f"{ev.get('hora', '')} · {ev.get('texto', '')}", (X0 + PAD, ry + 20), cor="texto_2",
                  tam=TAM_PEQ, largura_max=LARG - 2 * PAD)
    y = y0 + altura_eq + 3 * G

    # Plano do dia
    plano = snapshot.get("plan")
    y0 = y
    y = _cartao(sup, q, y, 64, "Plano do dia")
    if plano:
        tarefas = plano.get("tasks") or []
        feitas = sum(1 for t in tarefas if str(t.get("status", "PENDENTE")) != "PENDENTE")
        total = int(plano.get("task_count", len(tarefas)))
        texto(sup, q, f"{feitas} de {total} tarefas concluídas", (X0 + PAD, y), cor="texto", negrito=True)
        texto(sup, q, str(plano.get("day", "")), (X1 - PAD, y), cor="texto_2", alinhar="dir")
    else:
        texto(sup, q, "Plano ainda não gerado. Clique em Plano.", (X0 + PAD, y), cor="texto_2",
              largura_max=LARG - 2 * PAD)
    y = y0 + 64 + 3 * G

    # Atividade recente (conversas e entregas entre os agentes)
    feed = list(snapshot.get("feed") or [])
    altura = ALTURA - PAD - y
    if altura >= 70:
        y = _cartao(sup, q, y, altura, "Atividade recente")
        if not feed:
            texto(sup, q, "Conversas e entregas entre os agentes aparecem aqui.", (X0 + PAD, y),
                  cor="texto_2", tam=TAM_PEQ + 1, largura_max=LARG - 2 * PAD)
        cabem = max(1, (altura - 40) // 20)
        for linha in reversed(feed[-cabem:]):
            texto(sup, q, linha, (X0 + PAD, y), cor="texto", tam=TAM_PEQ + 1, largura_max=LARG - 2 * PAD)
            y += 20


def _detalhe_oferta(sup: pygame.Surface, q: Quadro | None, oferta: dict[str, Any]) -> None:
    y = CONTEUDO_Y + PAD
    r = texto(sup, q, "← Voltar", (X0, y), cor="destaque", tam=TAM_DADO, negrito=True)
    if q is not None:
        q.clicavel(r.inflate(12, 10), "oferta", None)
    y += 32
    rect = pygame.Rect(X0, y, LARG, 300)
    caixa(sup, rect, fundo="elevada")
    yy = y + PAD
    texto(sup, q, nome_limpo(oferta), (X0 + PAD, yy), cor="texto", tam=TAM_SUB, negrito=True,
          largura_max=LARG - 2 * PAD)
    yy += 30
    _selo(sup, q, eh_simulada(oferta), (X0 + PAD, yy))
    yy += 28
    score = int(oferta.get("score", 0))
    cor = "sucesso" if score >= 70 else ("alerta" if score >= 45 else "texto_2")
    yy = _linha_valor(sup, q, yy, "Score", str(score), cor=cor)
    yy = _linha_valor(sup, q, yy, "Nicho", str(oferta.get("niche") or "—"))
    yy = _linha_valor(sup, q, yy, "Preço", dinheiro(oferta.get("price")))
    yy = _linha_valor(sup, q, yy, "Comissão", dinheiro(oferta.get("commission")))
    yy = _linha_valor(sup, q, yy, "Status", str(oferta.get("status") or "—").lower())
    origem = str(oferta.get("platform") or "") or ("simulação local" if eh_simulada(oferta) else "—")
    yy = _linha_valor(sup, q, yy, "Origem", origem)
    encontrada = str(oferta.get("found_at") or "")[:16].replace("T", " ") or "—"
    yy = _linha_valor(sup, q, yy, "Encontrada em", encontrada)
    texto(sup, q, "Próximo passo", (X0 + PAD, yy + 4), cor="texto_2", tam=TAM_PEQ, negrito=True)
    passo = _proximo_passo(oferta)
    for i, linha in enumerate(quebrar_linhas(fonte(TAM_DADO), passo, LARG - 2 * PAD)[:2]):
        texto(sup, q, linha, (X0 + PAD, yy + 22 + i * 18), cor="texto", tam=TAM_DADO)


def _proximo_passo(oferta: dict[str, Any]) -> str:
    if eh_simulada(oferta):
        return "Oferta simulada: serve para treinar o fluxo. Configure uma fonte real para ofertas de verdade."
    status = str(oferta.get("status", "")).upper()
    if status in ("ENCONTRADA", "COLETADA"):
        return "Validar no Verificador antes de qualquer teste."
    if status == "VALIDADA":
        return f"Abrir teste com teto: /teste {oferta.get('id', '')}"
    if status in ("EM_TESTE", "TESTANDO"):
        return "Acompanhar o teste e decidir nos dias 2, 4 e 7."
    return "Revisar no chat com o Diretor."


def _aba_ofertas(sup: pygame.Surface, q: Quadro | None, snapshot: dict[str, Any], estado: EstadoPainel) -> None:
    todas = list((snapshot.get("pipeline") or {}).get("offers") or [])
    if estado.oferta_id:
        oferta = next((o for o in todas if o.get("id") == estado.oferta_id), None)
        if oferta is not None:
            _detalhe_oferta(sup, q, oferta)
            return
        estado.oferta_id = None

    ofertas, mostrar, _ = ofertas_visiveis(snapshot, estado)
    y = CONTEUDO_Y + PAD
    texto(sup, q, f"{len(ofertas)} oferta(s)", (X0, y), cor="texto", negrito=True)
    rotulo = "Mostrar simuladas: sim" if mostrar else "Mostrar simuladas: não"
    r = texto(sup, q, rotulo, (X1, y), cor="destaque", tam=TAM_PEQ + 1, alinhar="dir")
    if q is not None:
        q.clicavel(r.inflate(12, 10), "simuladas", not mostrar)
        q.tooltip(r, "Ofertas simuladas são de treino. Ficam escondidas quando há ofertas reais.")
    y += 30
    if not ofertas:
        if todas and not mostrar:
            _vazio(sup, q, y, "Nenhuma oferta real ainda", ["As simuladas estão escondidas. Clique em "
                   "\"Mostrar simuladas\" para vê-las."])
        else:
            _vazio(sup, q, y, "Nenhuma oferta coletada", ["Clique em Coletar na barra de ações.",
                   "Para ofertas reais, configure Meta Ads, Hotmart ou SerpAPI."])
        return

    altura_linha = 56
    limite = ALTURA - PAD  # o painel vai até o fim da janela
    visiveis = max(1, (limite - y) // (altura_linha + G))
    estado.scroll_ofertas = max(0, min(estado.scroll_ofertas, max(0, len(ofertas) - visiveis)))
    for oferta in ofertas[estado.scroll_ofertas: estado.scroll_ofertas + visiveis]:
        rect = pygame.Rect(X0, y, LARG, altura_linha)
        caixa(sup, rect, fundo="elevada")
        score = int(oferta.get("score", 0))
        cor = "sucesso" if score >= 70 else ("alerta" if score >= 45 else "texto_2")
        texto(sup, q, str(score), (X1 - PAD, y + 8), cor=cor, tam=TAM_TIT, negrito=True, alinhar="dir")
        texto(sup, q, nome_limpo(oferta), (X0 + PAD, y + 8), cor="texto", negrito=True, largura_max=LARG - 2 * PAD - 44)
        w = _selo(sup, q, eh_simulada(oferta), (X0 + PAD, y + 31))
        texto(sup, q, f"{oferta.get('niche') or '—'} · {dinheiro(oferta.get('price'))}",
              (X0 + PAD + w + 2 * G, y + 31), cor="texto_2", tam=TAM_PEQ + 1,
              largura_max=LARG - 2 * PAD - w - 2 * G - 44)
        if q is not None:
            q.clicavel(rect, "oferta", oferta.get("id"))
        y += altura_linha + G
    if len(ofertas) > visiveis:
        texto(sup, q, f"Role para ver mais ({len(ofertas) - visiveis})", (X0, ALTURA - PAD - 14),
              cor="texto_2", tam=TAM_PEQ)


def _aba_funil(sup: pygame.Surface, q: Quadro | None, snapshot: dict[str, Any]) -> None:
    y = CONTEUDO_Y + PAD
    funil = snapshot.get("funil")
    if not funil:
        _vazio(sup, q, y, "Nenhuma métrica importada", [
            "Exporte o relatório do Gerenciador de Anúncios (CSV ou XLSX).",
            "Arraste o arquivo para a janela ou digite no chat: /importar caminho\\arquivo.csv",
        ])
        return
    etapas = [
        ("Impressões", funil.get("impressoes") or 0),
        ("Cliques", funil.get("cliques") or 0),
        ("Compras", funil.get("compras") or 0),
    ]
    taxas = [("CTR", funil.get("ctr")), ("Conversão", funil.get("conversao"))]
    y0 = y
    y = _cartao(sup, q, y, 214, f"Funil · desde {funil.get('desde', '')}")
    maximo = max(1, etapas[0][1])
    for i, (rotulo, valor) in enumerate(etapas):
        texto(sup, q, rotulo, (X0 + PAD, y), cor="texto_2")
        texto(sup, q, numero(valor), (X1 - PAD, y), cor="texto", negrito=True, alinhar="dir")
        barra(sup, pygame.Rect(X0 + PAD, y + 22, LARG - 2 * PAD, 6), float(valor), float(maximo), cor="destaque")
        y += 36
        if i < len(taxas):
            nome, valor_taxa = taxas[i]
            txt = f"↓ {nome}: {numero(valor_taxa * 100, 2)}%" if valor_taxa is not None else f"↓ {nome}: —"
            texto(sup, q, txt, (X0 + PAD + 2 * G, y - 6), cor="texto_2", tam=TAM_PEQ)
            y += 14
    texto(sup, q, "Página e checkout não vêm no CSV do Meta.", (X0 + PAD, y0 + 214 - 22), cor="texto_2",
          tam=TAM_PEQ, largura_max=LARG - 2 * PAD)
    y = y0 + 214 + 3 * G
    y = _cartao(sup, q, y, 120, "Resultado")
    y = _linha_valor(sup, q, y, "Gasto", dinheiro(funil.get("gasto")))
    y = _linha_valor(sup, q, y, "Receita", dinheiro(funil.get("receita")))
    roas = funil.get("roas")
    y = _linha_valor(sup, q, y, "CPA · ROAS", f"{dinheiro(funil.get('cpa'))} · "
                     f"{numero(roas, 2) if roas is not None else '—'}")


def _botao(sup: pygame.Surface, q: Quadro | None, rect: pygame.Rect, rotulo: str, acao: str,
           dado: Any = None, *, ativo: bool = True, marcado: bool = False, tooltip: str | None = None,
           seta: str | None = None) -> None:
    """Botão desenhado (clicável pelo Quadro). Inativo fica cinza e só mostra a dica."""
    caixa(sup, rect, fundo="elevada" if marcado else "superficie", borda="destaque" if marcado else "borda", raio=5)
    cor = "destaque" if marcado else ("texto" if ativo else "borda")
    if seta:
        cx, cy = rect.center
        if seta == "cima":
            pontos = [(cx - 5, cy + 3), (cx + 5, cy + 3), (cx, cy - 3)]
        else:
            pontos = [(cx - 5, cy - 3), (cx + 5, cy - 3), (cx, cy + 3)]
        pygame.draw.polygon(sup, COR[cor], pontos)
    else:
        texto(sup, q, rotulo, (rect.centerx, rect.y + (rect.height - 15) // 2), cor=cor, tam=TAM_PEQ + 1,
              negrito=marcado, alinhar="centro", largura_max=rect.width - 6)
    if q is not None:
        if ativo:
            q.clicavel(rect, acao, dado)
        if tooltip:
            q.tooltip(rect, tooltip)


def provedor_para_manual(ia: dict[str, Any]) -> str | None:
    """Ao escolher "Manual" sem dizer qual: fixa o último usado ou o primeiro pronto."""
    if ia.get("ultimo"):
        return str(ia["ultimo"])
    for p in ia.get("provedores") or []:
        if p.get("status") in ("ativo", "pronto"):
            return str(p.get("id"))
    return None


def linha_status_ia(p: dict[str, Any]) -> str:
    status = str(p.get("status", "offline"))
    motivo = str(p.get("motivo") or "")
    if status == "desabilitado":
        return "Desligado. Clique em Ligar para usar."
    if motivo:
        return motivo
    return f"modelo {p.get('modelo')}" if p.get("modelo") else "pronto para uso"


def _aba_ia(sup: pygame.Surface, q: Quadro | None, snapshot: dict[str, Any]) -> None:
    y = CONTEUDO_Y + PAD
    ia = snapshot.get("ia") or {}
    provedores = ia.get("provedores") or []
    manual = ia.get("modo") == "manual" and bool(ia.get("fixado"))

    # Modo: Automático | Manual
    metade = LARG // 2 - G // 2
    alvo_manual = provedor_para_manual(ia)
    _botao(sup, q, pygame.Rect(X0, y, metade, 28), "Automático", "ia", ("ia_modo", "automatico"),
           marcado=not manual, ativo=manual, tooltip="Usa o primeiro provedor disponível da fila e troca sozinho.")
    _botao(sup, q, pygame.Rect(X1 - metade, y, metade, 28), "Manual", "ia", ("ia_fixar", alvo_manual),
           marcado=manual, ativo=not manual and alvo_manual is not None,
           tooltip=("Fica num provedor só. Se ele falhar, eu pergunto antes de trocar."
                    if alvo_manual or manual else "Nenhum provedor pronto para fixar agora."))
    y += 36
    if manual:
        modo = f"Fixado em {NOME_IA.get(ia['fixado'], ia['fixado'])}. Se falhar, pergunto antes de trocar."
    else:
        modo = "Uso o primeiro disponível, na ordem abaixo."
    texto(sup, q, modo, (X0, y), cor="texto_2", tam=TAM_PEQ + 1, largura_max=LARG)
    y += 24
    if not provedores:
        _vazio(sup, q, y, "Verificando provedores…", ["O estado aparece em alguns segundos."])
        return

    ordem = [str(p.get("id")) for p in provedores]
    altura = 108
    for i, p in enumerate(provedores):
        pid = str(p.get("id", ""))
        rect = pygame.Rect(X0, y, LARG, altura)
        em_uso = pid == ia.get("ultimo")
        caixa(sup, rect, fundo="elevada", borda="destaque" if em_uso else "borda")
        status = str(p.get("status", "offline"))
        cor = STATUS_IA_COR.get(status, "texto_2")
        if em_uso:  # faixa de destaque na lateral de quem respondeu por último
            pygame.draw.rect(sup, COR["destaque"], (rect.x + 1, rect.y + RAIO, 3, rect.height - 2 * RAIO))
        avatar_ia(sup, pid, (X0 + PAD + 9, y + 18), apagado=status == "desabilitado")
        nome = NOME_IA.get(pid, str(p.get("nome", "")))
        rn = texto(sup, q, f"{i + 1}. {nome}", (X0 + PAD + 24, y + 9), cor="texto", negrito=True)
        texto(sup, q, CATEGORIA_TEXTO.get(p.get("categoria", ""), ""), (rn.right + 2 * G, y + 11),
              cor="texto_2", tam=TAM_PEQ)
        selo(sup, q, STATUS_IA_TEXTO.get(status, status), (X1 - PAD, y + 8), cor)
        texto(sup, q, linha_status_ia(p), (X0 + PAD, y + 32), cor="texto_2", tam=TAM_PEQ + 1,
              largura_max=LARG - 2 * PAD)
        if p.get("controla_saldo"):
            saldo, inicial = float(p.get("saldo") or 0), float(p.get("saldo_inicial") or 0)
            barra(sup, pygame.Rect(X0 + PAD, y + 56, 90, 5), saldo, inicial or 1,
                  cor=("texto_2" if status == "desabilitado"
                       else "alerta" if inicial and saldo / inicial < 0.2 else "sucesso"),
                  marca=float(p.get("limiar") or 0))
            unidade = UNIDADE_TEXTO.get(str(p.get("unidade", "")), str(p.get("unidade", "")))
            info = (f"{numero(saldo)}/{numero(inicial)} {unidade} · "
                    f"limiar {numero(float(p.get('limiar') or 0))}")
            texto(sup, q, info, (X0 + PAD + 98, y + 50), cor="texto_2", tam=TAM_PEQ,
                  largura_max=LARG - 2 * PAD - 98,
                  tooltip=f"Saldo {p.get('fonte_saldo', 'estimado')}. Se o site do provedor mostrar outro "
                          "valor, clique em Saldo…")
        else:
            lat = p.get("latencia_ms") or 0
            info = f"sem limite de saldo · {int(lat)} ms em média" if lat else "sem limite de saldo"
            texto(sup, q, info, (X0 + PAD, y + 50), cor="texto_2", tam=TAM_PEQ, largura_max=LARG - 2 * PAD)

        # Botões: Usar este · Ligar/Desligar · subir · descer · Saldo…
        by = y + 74
        bx = X0 + PAD
        fixado_aqui = manual and ia.get("fixado") == pid
        _botao(sup, q, pygame.Rect(bx, by, 80, 24), "Em uso" if fixado_aqui else "Usar este", "ia",
               ("ia_fixar", pid), ativo=not fixado_aqui, marcado=fixado_aqui,
               tooltip=f"Fixa {nome} (modo manual).")
        bx += 86
        ligado = status != "desabilitado"
        _botao(sup, q, pygame.Rect(bx, by, 76, 24), "Desligar" if ligado else "Ligar", "ia",
               ("ia_habilitar", {"provedor": pid, "habilitado": not ligado}),
               tooltip=f"Tira {nome} da fila." if ligado else f"Coloca {nome} de volta na fila.")
        bx += 82
        acima = ordem[:]
        if i > 0:
            acima[i - 1], acima[i] = acima[i], acima[i - 1]
        _botao(sup, q, pygame.Rect(bx, by, 26, 24), "", "ia", ("ia_ordem", acima), ativo=i > 0, seta="cima",
               tooltip="Sobe na fila (é tentado antes).")
        bx += 30
        abaixo = ordem[:]
        if i < len(ordem) - 1:
            abaixo[i + 1], abaixo[i] = abaixo[i], abaixo[i + 1]
        _botao(sup, q, pygame.Rect(bx, by, 26, 24), "", "ia", ("ia_ordem", abaixo), ativo=i < len(ordem) - 1,
               seta="baixo", tooltip="Desce na fila.")
        bx += 32
        if p.get("controla_saldo"):
            _botao(sup, q, pygame.Rect(bx, by, X1 - PAD - bx, 24), "Saldo…", "preencher", f"/saldo {pid} ",
                   tooltip=f"Corrige o saldo pelo chat: /saldo {pid} <valor>. Limiar: /limiar {pid} 10%")
        y += altura + 2 * G
    y = _cartao_ultima_resposta(sup, q, y, ia)
    texto(sup, q, "Atalho: Ctrl+I. No chat: /ia auto · /ia ollama · /saldo · /limiar", (X0, y + G),
          cor="texto_2", tam=TAM_PEQ, largura_max=LARG)


# Cores dos avatares das IAs (só identificação visual; não são marcas).
COR_AVATAR_IA = {"groq": (232, 120, 72), "cloudflare": (240, 168, 64), "claude_code": (196, 132, 96),
                 "ollama": (120, 168, 220)}
SIGLA_IA = {"groq": "G", "cloudflare": "CF", "claude_code": "CC", "ollama": "O"}


def avatar_ia(sup: pygame.Surface, pid: str, centro: tuple[int, int], *, apagado: bool = False) -> None:
    cor = COR_AVATAR_IA.get(pid, (140, 150, 170))
    if apagado:
        cor = tuple(int(c * 0.45 + COR["elevada"][k] * 0.55) for k, c in enumerate(cor))
    pygame.draw.circle(sup, cor, centro, 9)
    img = fonte(TAM_PEQ - 1 if len(SIGLA_IA.get(pid, "?")) > 1 else TAM_PEQ, negrito=True).render(
        SIGLA_IA.get(pid, "?"), True, COR["fundo"])
    sup.blit(img, (centro[0] - img.get_width() // 2, centro[1] - img.get_height() // 2))


def selo(sup: pygame.Surface, q: Quadro | None, rotulo: str, topo_dir: tuple[int, int], cor: str) -> pygame.Rect:
    """Selo arredondado (pílula) com a cor do estado, alinhado pela direita."""
    f = fonte(TAM_PEQ, negrito=True)
    w = f.size(rotulo.upper())[0] + 3 * G
    r = pygame.Rect(topo_dir[0] - w, topo_dir[1], w, 20)
    fundo = tuple(int(COR[cor][k] * 0.22 + COR["elevada"][k] * 0.78) for k in range(3))
    pygame.draw.rect(sup, fundo, r, border_radius=10)
    pygame.draw.rect(sup, COR[cor], r, 1, border_radius=10)
    texto(sup, q, rotulo.upper(), (r.centerx, r.y + 3), cor=cor, tam=TAM_PEQ, negrito=True, alinhar="centro")
    return r


def _cartao_ultima_resposta(sup: pygame.Surface, q: Quadro | None, y: int, ia: dict[str, Any]) -> int:
    """Quem respondeu por último, com qual modelo e quão rápido (barra de velocidade)."""
    altura = 76
    rect = pygame.Rect(X0, y, LARG, altura)
    caixa(sup, rect, fundo="superficie", borda="borda")
    texto(sup, q, "ÚLTIMA RESPOSTA", (X0 + PAD, y + 10), cor="texto_2", tam=TAM_PEQ, negrito=True)
    ultimo = ia.get("ultimo")
    if not ultimo:
        texto(sup, q, "Nenhuma resposta ainda. Mande algo no chat.", (X0 + PAD, y + 32), cor="texto_2",
              largura_max=LARG - 2 * PAD)
        return y + altura + 2 * G
    avatar_ia(sup, str(ultimo), (X0 + PAD + 9, y + 42))
    nome = NOME_IA.get(ultimo, str(ultimo))
    modelo = str(ia.get("ultimo_modelo") or "")
    rn = texto(sup, q, nome, (X0 + PAD + 24, y + 32), cor="texto", negrito=True)
    texto(sup, q, modelo, (rn.right + 2 * G, y + 34), cor="texto_2", tam=TAM_PEQ,
          largura_max=X1 - PAD - rn.right - 2 * G)
    lat = float(ia.get("ultima_latencia_ms") or 0) / 1000
    cor = "sucesso" if lat < 3 else "alerta" if lat < 10 else "erro"
    rotulo = "rápida" if lat < 3 else "normal" if lat < 10 else "lenta"
    texto(sup, q, f"{numero(lat, 1)} s · {rotulo}", (X1 - PAD, y + 54), cor=cor, tam=TAM_PEQ, negrito=True,
          alinhar="dir")
    barra(sup, pygame.Rect(X0 + PAD + 24, y + 59, LARG - 2 * PAD - 24 - 96, 5), max(0.0, 15 - lat), 15, cor=cor)
    return y + altura + 2 * G


# ===================================================================== contador "1ª oferta em"

CONTADOR_W = 210
LINHA_TEMPO_W = 360


def texto_contador(contador: dict[str, Any] | None, agora: float) -> tuple[str, str, str]:
    """(texto principal, cor, complemento). Ex.: ("1ª oferta em 00:14", "texto", "atrasada +0:20")."""
    if not contador:
        return "Preparando a 1ª análise…", "texto_2", ""
    estado = contador.get("estado")
    if estado == "pausado":
        return "Pausado", "alerta", "o Minerador está pausado"
    fim = contador.get("fim_ts")
    if fim is None:
        return "Preparando a 1ª análise…", "texto_2", ""
    restante = max(0.0, float(fim) - agora)
    principal = f"{contador.get('rotulo', '1ª oferta em')} {mmss(restante)}"
    atraso = float(contador.get("atraso_s") or 0)
    if atraso > 0:
        return principal, "alerta", f"atrasada +{mmss(atraso)}"
    if estado == "andamento":
        return principal, "destaque", ""
    return principal, "texto", ""


def rect_contador(titulo_right: int, status_right: int) -> pygame.Rect:
    meio = TOPO_H // 2
    return pygame.Rect(max(titulo_right, status_right) + 6 * G, meio - 13, CONTADOR_W, 26)


def _desenhar_contador(sup: pygame.Surface, q: Quadro | None, rect: pygame.Rect,
                       contador: dict[str, Any] | None, agora: float) -> None:
    principal, cor, extra = texto_contador(contador, agora)
    caixa(sup, rect, fundo="elevada", borda="alerta" if cor == "alerta" else "borda", raio=13)
    meio = rect.centery
    # Relógio desenhado (fontes do Windows nem sempre têm o emoji).
    pygame.draw.circle(sup, COR[cor if cor != "texto" else "texto_2"], (rect.x + 14, meio), 6, 1)
    pygame.draw.line(sup, COR[cor if cor != "texto" else "texto_2"], (rect.x + 14, meio), (rect.x + 14, meio - 4))
    pygame.draw.line(sup, COR[cor if cor != "texto" else "texto_2"], (rect.x + 14, meio), (rect.x + 17, meio))
    texto(sup, q, principal, (rect.x + 26, meio - 9), cor="texto" if cor == "texto_2" else cor, tam=TAM_DADO,
          negrito=True, largura_max=rect.width - 34)
    if q is not None:
        dica = "Clique para ver as etapas da análise."
        if extra:
            dica = f"{extra.capitalize()}. {dica}"
        if contador and contador.get("aviso_fonte"):
            dica += f" {contador['aviso_fonte']}."
        q.clicavel(rect, "contador", None)
        q.tooltip(rect, dica)


def _icone_etapa(sup: pygame.Surface, estado: str, centro: tuple[int, int]) -> str:
    """Desenha ✔ / ● / ○ / – / × e devolve a cor usada."""
    x, y = centro
    if estado == "feita":
        pygame.draw.lines(sup, COR["sucesso"], False, [(x - 5, y), (x - 1, y + 4), (x + 5, y - 4)], 2)
        return "sucesso"
    if estado == "andamento":
        pygame.draw.circle(sup, COR["destaque"], centro, 5)
        return "destaque"
    if estado == "erro":
        pygame.draw.line(sup, COR["erro"], (x - 4, y - 4), (x + 4, y + 4), 2)
        pygame.draw.line(sup, COR["erro"], (x - 4, y + 4), (x + 4, y - 4), 2)
        return "erro"
    if estado == "pulada":
        pygame.draw.line(sup, COR["texto_2"], (x - 4, y), (x + 4, y), 2)
        return "texto_2"
    pygame.draw.circle(sup, COR["texto_2"], centro, 5, 1)
    return "texto_2"


def rect_linha_tempo(contador: dict[str, Any] | None, ancora: pygame.Rect) -> pygame.Rect:
    etapas = (contador or {}).get("etapas") or []
    motivos = sum(1 for e in etapas if e.get("motivo") and e.get("estado") != "feita")
    altura = 56 + 30 * max(len(etapas), 1) + 16 * motivos + (64 if (contador or {}).get("aviso_fonte") else 0)
    return pygame.Rect(ancora.x, ancora.bottom + G, LINHA_TEMPO_W, altura)


def draw_linha_tempo(sup: pygame.Surface, contador: dict[str, Any] | None, ancora: pygame.Rect,
                     q: Quadro | None = None, *, agora: float) -> None:
    """Etapas da análise: ✔ feita, ● em andamento, ○ pendente, com o tempo de cada uma."""

    def desenhar() -> None:
        rect = rect_linha_tempo(contador, ancora)
        pygame.draw.rect(sup, (0, 0, 0), rect.move(0, 3), border_radius=8)
        caixa(sup, rect, fundo="elevada", borda="destaque", raio=8)
        if q is not None:
            q.clicavel(rect, "nada", None)
        principal, cor, extra = texto_contador(contador, agora)
        x0, x1 = rect.x + PAD, rect.right - PAD
        r = texto(sup, q, principal, (x0, rect.y + 12), cor="texto", negrito=True)
        if extra:
            texto(sup, q, extra, (x1, rect.y + 13), cor=cor, tam=TAM_PEQ + 1, alinhar="dir",
                  largura_max=x1 - r.right - 2 * G)
        y = rect.y + 40
        etapas = (contador or {}).get("etapas") or []
        if not etapas:
            texto(sup, q, "A primeira rodada começa em instantes.", (x0, y + 6), cor="texto_2", tam=TAM_PEQ + 1)
            y += 30
        for e in etapas:
            estado = str(e.get("estado", "pendente"))
            cor_e = _icone_etapa(sup, estado, (x0 + 6, y + 10))
            texto(sup, q, str(e.get("nome", "")), (x0 + 22, y + 2), cor="texto" if estado != "pendente" else "texto_2")
            valor = str(e.get("texto", ""))
            cor_valor = "alerta" if valor.startswith("atrasada") else cor_e
            texto(sup, q, valor, (x1, y + 3), cor=cor_valor, tam=TAM_PEQ + 1, alinhar="dir")
            y += 30
            motivo = str(e.get("motivo") or "")
            if motivo and estado != "feita":
                texto(sup, q, motivo, (x0 + 22, y - 10), cor="alerta" if estado == "andamento" else "texto_2",
                      tam=TAM_PEQ, largura_max=x1 - x0 - 22)
                y += 16
        aviso = (contador or {}).get("aviso_fonte")
        if aviso:
            separador(sup, x0, x1, y + 2)
            texto(sup, q, str(aviso), (x0, y + 12), cor="alerta", tam=TAM_PEQ + 1, largura_max=x1 - x0)
            _botao(sup, q, pygame.Rect(x0, y + 32, 150, 24), "Configurar fontes", "fontes", None,
                   tooltip="Mostra no chat como ligar Meta Ads e Hotmart.")

    com_regiao(q, "linha_tempo", desenhar)


# ===================================================================== menu rápido de IA

MENU_IA_W = 320
MENU_IA_LINHA = 34


def rect_menu_ia(snapshot: dict[str, Any]) -> pygame.Rect:
    chip_ia = _rects_topo(snapshot)[2]
    n = len((snapshot.get("ia") or {}).get("provedores") or [])
    altura = MENU_IA_LINHA * (n + 2) + 3 * G
    x = max(PAD, min(chip_ia.x, LARGURA - PAD - MENU_IA_W))
    return pygame.Rect(x, chip_ia.bottom + G, MENU_IA_W, altura)


def draw_menu_ia(sup: pygame.Surface, snapshot: dict[str, Any], q: Quadro | None = None) -> None:
    """Menu do chip de IA: Automático, cada provedor (fixar) e o painel completo."""

    def desenhar() -> None:
        ia = snapshot.get("ia") or {}
        provedores = ia.get("provedores") or []
        manual = ia.get("modo") == "manual" and bool(ia.get("fixado"))
        caixa_rect = rect_menu_ia(snapshot)
        pygame.draw.rect(sup, (0, 0, 0), caixa_rect.move(0, 3), border_radius=8)
        caixa(sup, caixa_rect, fundo="elevada", borda="destaque", raio=8)
        if q is not None:
            q.clicavel(caixa_rect, "nada", None)  # clique no fundo do menu não faz nada
        x0, x1 = caixa_rect.x + PAD, caixa_rect.right - PAD
        y = caixa_rect.y + G

        def linha(rotulo: str, detalhe: str, cor_ponto: str | None, marcado: bool, acao: str, dado: Any,
                  dica: str | None) -> None:
            nonlocal y
            r = pygame.Rect(caixa_rect.x + G, y, caixa_rect.width - 2 * G, MENU_IA_LINHA - 2)
            if marcado:
                pygame.draw.rect(sup, COR["superficie"], r, border_radius=5)
                pygame.draw.rect(sup, COR["destaque"], (r.x, r.y + 6, 3, r.height - 12))
            if cor_ponto:
                ponto(sup, (x0 + 4, r.centery), cor_ponto, 4)
            rr = texto(sup, q, rotulo, (x0 + 16, r.y + 8), cor="destaque" if marcado else "texto", negrito=marcado)
            if detalhe:
                texto(sup, q, detalhe, (x1, r.y + 9), cor="texto_2", tam=TAM_PEQ + 1, alinhar="dir",
                      largura_max=x1 - rr.right - 3 * G)
            if q is not None:
                q.clicavel(r, acao, dado)
                if dica:
                    q.tooltip(r, dica)
            y += MENU_IA_LINHA

        linha("Automático", "troca sozinho", None, not manual, "ia", ("ia_modo", "automatico"),
              "Usa o primeiro provedor disponível da fila.")
        for p in provedores:
            pid = str(p.get("id", ""))
            status = str(p.get("status", "offline"))
            nome = NOME_IA.get(pid, str(p.get("nome", "")))
            detalhe = STATUS_IA_TEXTO.get(status, status)
            if p.get("motivo") and status != "desabilitado":
                detalhe = str(p.get("motivo"))
            linha(nome, detalhe, STATUS_IA_COR.get(status, "texto_2"), manual and ia.get("fixado") == pid,
                  "ia", ("ia_fixar", pid), f"Usar só {nome} (modo manual). {linha_status_ia(p)}")
        separador(sup, caixa_rect.x + G, caixa_rect.right - G, y + 1)
        y += G
        linha("Painel completo", "Ctrl+I", None, False, "aba", "ia", "Ordem da fila, ligar/desligar e saldo.")

    com_regiao(q, "menu_ia", desenhar)


# ===================================================================== pergunta de troca (modo manual)

PERGUNTA_W = 540


def rect_pergunta_troca() -> pygame.Rect:
    return pygame.Rect((MAPA_W - PERGUNTA_W) // 2, TOPO_H + 14 * G, PERGUNTA_W, 112)


def draw_pergunta_troca(sup: pygame.Surface, pergunta: dict[str, Any] | None, q: Quadro | None = None) -> None:
    """Pergunta do modo manual: trocar para o próximo disponível ou manter."""
    if not pergunta:
        return

    def desenhar() -> None:
        rect = rect_pergunta_troca()
        pygame.draw.rect(sup, (0, 0, 0), rect.move(0, 3), border_radius=8)
        caixa(sup, rect, fundo="elevada", borda="alerta", raio=8)
        if q is not None:
            q.clicavel(rect, "nada", None)
        texto(sup, q, "A IA escolhida falhou", (rect.x + PAD, rect.y + 12), cor="alerta", negrito=True)
        linhas = quebrar_linhas(fonte(TAM_DADO), str(pergunta.get("pergunta", "")), rect.width - 2 * PAD)[:2]
        for i, linha in enumerate(linhas):
            texto(sup, q, linha, (rect.x + PAD, rect.y + 36 + i * 18), cor="texto")
        by = rect.bottom - 36
        para = NOME_IA.get(str(pergunta.get("para")), str(pergunta.get("para")))
        _botao(sup, q, pygame.Rect(rect.right - PAD - 252, by, 148, 26), f"Trocar p/ {para}", "troca_resp", True,
               marcado=True, tooltip="Fixa o outro provedor e repete o seu último pedido.")
        _botao(sup, q, pygame.Rect(rect.right - PAD - 96, by, 96, 26), "Manter", "troca_resp", False,
               tooltip="Continua no provedor fixado. Nada é trocado.")

    com_regiao(q, "pergunta", desenhar)


SECOES_MSG: list[tuple[str, str]] = [
    ("telegram", "Telegram"),
    ("discord", "Discord"),
    ("enviar", "O que enviar"),
    ("fila", "Fila"),
]
TIPOS_ENVIO_TEXTO: list[tuple[str, str]] = [
    ("oferta_validada", "Oferta nova validada"),
    ("resumo_diario", "Resumo diário"),
    ("troca_ia", "Troca de IA"),
    ("precisa_de_voce", "Precisa de você (aprovação)"),
    ("gasto_teto", "Gasto acima do teto"),
]
CMD_TELEGRAM = 'setx TELEGRAM_BOT_TOKEN "SEU_TOKEN"'
CMD_DISCORD = 'setx DISCORD_WEBHOOK_URL "SUA_URL"'
AVISO_REINICIAR = "Reinicie o escritório para aplicar a nova chave."
ESTADO_MSG_TEXTO = {"PENDENTE": "na fila", "ENVIADA": "enviada", "FALHOU": "falhou", "BLOQUEADA": "bloqueada"}
ESTADO_MSG_COR = {"PENDENTE": "alerta", "ENVIADA": "sucesso", "FALHOU": "erro", "BLOQUEADA": "texto_2"}


def _canal(m: dict[str, Any], nome: str) -> dict[str, Any]:
    for c in m.get("channels") or []:
        if str(c.get("channel", "")).upper() == nome:
            return c
    return {}


def status_canal(canal: dict[str, Any]) -> tuple[str, str]:
    """("Conectado · último envio 14:32", cor) ou o erro exato."""
    erro = str(canal.get("ultimo_erro") or "")
    ultimo = canal.get("ultimo_envio")
    if canal.get("configured"):
        if erro:
            return f"Erro: {erro}", "erro"
        if ultimo:
            return f"Conectado · último envio {datetime.fromtimestamp(float(ultimo)).strftime('%H:%M')}", "sucesso"
        return "Pronto · ainda não enviou nada", "sucesso"
    if erro:
        return f"Erro: {erro}", "erro"
    if canal.get("token_presente"):
        return "Token encontrado · falta escolher o chat", "alerta"
    return "Não conectado", "texto_2"


def _passo(sup: pygame.Surface, q: Quadro | None, y: int, numero: int, feito: bool, titulo: str,
           texto_passo: str) -> int:
    """Desenha "✔ 1. Título" + texto quebrado. Devolve o y seguinte."""
    _icone_etapa(sup, "feita" if feito else "pendente", (X0 + 6, y + 9))
    texto(sup, q, f"{numero}. {titulo}", (X0 + 20, y), cor="texto" if not feito else "sucesso", negrito=True,
          largura_max=LARG - 20)
    y += 21
    for linha in quebrar_linhas(fonte(TAM_PEQ + 1), texto_passo, LARG - 20)[:3]:
        texto(sup, q, linha, (X0 + 20, y), cor="texto_2", tam=TAM_PEQ + 1)
        y += 17
    return y + G


def _comando(sup: pygame.Surface, q: Quadro | None, y: int, comando: str) -> int:
    caixa_cmd = pygame.Rect(X0 + 20, y, LARG - 20, 26)
    caixa(sup, caixa_cmd, fundo="fundo", borda="borda", raio=4)
    texto(sup, q, comando, (caixa_cmd.x + G * 2, y + 6), cor="destaque", tam=TAM_PEQ,
          largura_max=caixa_cmd.width - 4 * G)
    y += 30
    _botao(sup, q, pygame.Rect(X0 + 20, y, 70, 24), "Copiar", "copiar", comando,
           tooltip="Copia o comando. Cole no PowerShell e troque o texto em maiúsculas pelo seu.")
    texto(sup, q, AVISO_REINICIAR, (X0 + 98, y + 5), cor="alerta", tam=TAM_PEQ, largura_max=LARG - 98)
    return y + 28 + G


def _cartao_status(sup: pygame.Surface, q: Quadro | None, y: int, canal: dict[str, Any]) -> int:
    rotulo, cor = status_canal(canal)
    rect = pygame.Rect(X0, y, LARG, 34)
    caixa(sup, rect, fundo="elevada", borda="erro" if cor == "erro" else "borda")
    ponto(sup, (X0 + PAD, y + 17), cor, 4)
    texto(sup, q, rotulo, (X0 + PAD + 12, y + 9), cor="texto" if cor != "erro" else "erro",
          largura_max=LARG - 2 * PAD - 12)
    return y + 34 + 3 * G


def _secao_telegram(sup: pygame.Surface, q: Quadro | None, y: int, m: dict[str, Any]) -> None:
    canal = _canal(m, "TELEGRAM")
    token = bool(canal.get("token_presente"))
    chat = bool(canal.get("chat_escolhido"))
    y = _cartao_status(sup, q, y, canal)
    y = _passo(sup, q, y, 1, token, "Crie o bot",
               "No Telegram, abra o @BotFather, mande /newbot, escolha um nome e copie o token que ele devolver.")
    y = _passo(sup, q, y, 2, token, "Salve o token no Windows",
               "No PowerShell, rode o comando abaixo com o seu token:")
    y = _comando(sup, q, y, CMD_TELEGRAM)
    y = _passo(sup, q, y, 3, chat, "Escolha o chat",
               "Mande qualquer mensagem para o seu bot e clique em Detectar chat.")
    _botao(sup, q, pygame.Rect(X0 + 20, y, 120, 26), "Detectar chat", "msg", ("msg_detectar", None), ativo=token,
           tooltip="Procura os chats que mandaram mensagem para o bot." if token
           else "Salve o token (passo 2) e reinicie o escritório antes.")
    pode_testar = token and chat
    _botao(sup, q, pygame.Rect(X0 + 148, y, 120, 26), "Enviar teste", "msg", ("msg_teste", "telegram"),
           ativo=pode_testar, tooltip='Manda "Escritório de Ofertas conectado ✅".' if pode_testar
           else "Falta o token ou o chat.")
    y += 34
    for c in (m.get("chats_detectados") or [])[:4]:
        r = pygame.Rect(X0 + 20, y, LARG - 20, 26)
        caixa(sup, r, fundo="elevada", borda="borda", raio=4)
        rotulo = f"{c.get('nome', '?')} · {c.get('id', '')}"
        texto(sup, q, rotulo, (r.x + 2 * G, y + 5), cor="texto", tam=TAM_PEQ + 1, largura_max=r.width - 70)
        texto(sup, q, "usar", (r.right - 2 * G, y + 5), cor="destaque", tam=TAM_PEQ + 1, alinhar="dir")
        if q is not None:
            q.clicavel(r, "msg", ("msg_escolher_chat", c.get("id")))
            q.tooltip(r, f"Usar este chat ({c.get('tipo', '')}). O id fica salvo no seu PC; não é segredo.")
        y += 30


def _secao_discord(sup: pygame.Surface, q: Quadro | None, y: int, m: dict[str, Any]) -> None:
    canal = _canal(m, "DISCORD")
    pronto = bool(canal.get("configured"))
    y = _cartao_status(sup, q, y, canal)
    y = _passo(sup, q, y, 1, pronto, "Crie o webhook",
               "No canal: Configurações do canal → Integrações → Webhooks → Novo webhook → Copiar URL do webhook.")
    y = _passo(sup, q, y, 2, pronto, "Salve a URL no Windows", "No PowerShell, rode o comando abaixo com a sua URL:")
    y = _comando(sup, q, y, CMD_DISCORD)
    _botao(sup, q, pygame.Rect(X0 + 20, y, 120, 26), "Enviar teste", "msg", ("msg_teste", "discord"), ativo=pronto,
           tooltip='Manda "Escritório de Ofertas conectado ✅".' if pronto
           else "Salve a URL (passo 2) e reinicie o escritório antes.")


def _secao_enviar(sup: pygame.Surface, q: Quadro | None, y: int, m: dict[str, Any]) -> None:
    prefs = m.get("prefs") or {}
    tipos = prefs.get("tipos") or {}
    hora = str(prefs.get("hora_resumo") or "20:00")
    texto(sup, q, "Avisar no Telegram/Discord quando:", (X0, y), cor="texto", negrito=True, largura_max=LARG)
    y += 28
    for chave, rotulo in TIPOS_ENVIO_TEXTO:
        marcado = bool(tipos.get(chave))
        quadrado = pygame.Rect(X0 + 2, y + 6, 16, 16)
        pygame.draw.rect(sup, COR["destaque"] if marcado else COR["superficie"], quadrado, border_radius=3)
        pygame.draw.rect(sup, COR["destaque"] if marcado else COR["borda"], quadrado, width=1, border_radius=3)
        if marcado:
            pygame.draw.lines(sup, COR["fundo"], False, [(X0 + 6, y + 14), (X0 + 9, y + 18), (X0 + 15, y + 10)], 2)
        rr = texto(sup, q, rotulo, (X0 + 28, y + 6), cor="texto" if marcado else "texto_2",
                   largura_max=LARG - 28 - (110 if chave == "resumo_diario" else 0))
        if q is not None:
            q.clicavel(pygame.Rect(X0, y, rr.right - X0 + 8, 30), "msg",
                       ("msg_tipo", {"tipo": chave, "marcado": not marcado}))
        if chave == "resumo_diario":
            _botao(sup, q, pygame.Rect(X1 - 108, y + 2, 26, 24), "", "msg", ("msg_hora", hora_somada(hora, -30)),
                   seta="baixo", tooltip="30 min mais cedo")
            texto(sup, q, f"às {hora}", (X1 - 54, y + 7), cor="texto", tam=TAM_PEQ + 1, alinhar="centro")
            _botao(sup, q, pygame.Rect(X1 - 26, y + 2, 26, 24), "", "msg", ("msg_hora", hora_somada(hora, 30)),
                   seta="cima", tooltip="30 min mais tarde")
        y += 34
    y += G
    for linha in ("Nada sai sem estar marcado.",
                  "E-mail, telefone, CPF ou CNPJ nunca saem do PC.",
                  "Ofertas simuladas chegam marcadas como SIMULADA."):
        texto(sup, q, linha, (X0, y), cor="texto_2", tam=TAM_PEQ + 1, largura_max=LARG)
        y += 18


def hora_somada(hora: str, minutos: int) -> str:
    h, mi = (int(x) for x in hora.split(":"))
    total = (h * 60 + mi + minutos) % (24 * 60)
    return f"{total // 60:02d}:{total % 60:02d}"


def _secao_fila(sup: pygame.Surface, q: Quadro | None, y: int, m: dict[str, Any]) -> None:
    stats = m.get("stats") or {}
    y0 = y
    y = _cartao(sup, q, y, 100, "Fila de envio")
    y = _linha_valor(sup, q, y, "Na fila", numero(stats.get("PENDENTE", 0)))
    y = _linha_valor(sup, q, y, "Enviadas", numero(stats.get("ENVIADA", 0)), cor="sucesso")
    falhas = int(stats.get("FALHOU", 0))
    _linha_valor(sup, q, y, "Falhas", numero(falhas), cor="erro" if falhas else "texto")
    y = y0 + 100 + 3 * G
    conectado = bool(m.get("connected"))
    _botao(sup, q, pygame.Rect(X0, y, 130, 26), "Enviar agora", "enviar_fila", None, ativo=conectado,
           tooltip="Envia o que está na fila." if conectado else "Nenhum canal conectado.")
    _botao(sup, q, pygame.Rect(X0 + 138, y, 150, 26), "Tentar falhas de novo", "msg", ("msg_retentar", None),
           ativo=falhas > 0, tooltip="Volta as mensagens que falharam para a fila.")
    y += 38
    recentes = m.get("recentes") or []
    if not recentes:
        texto(sup, q, "Nenhuma mensagem ainda.", (X0, y), cor="texto_2", tam=TAM_PEQ + 1)
        return
    texto(sup, q, "Últimas mensagens", (X0, y), cor="texto_2", tam=TAM_PEQ, negrito=True)
    y += 20
    for item in recentes[:5]:
        estado = str(item.get("estado", ""))
        rect = pygame.Rect(X0, y, LARG, 44)
        caixa(sup, rect, fundo="elevada", borda="borda")
        ponto(sup, (X0 + PAD - 4, y + 13), ESTADO_MSG_COR.get(estado, "texto_2"), 3)
        rotulo = f"{str(item.get('canal', '')).capitalize()} · {ESTADO_MSG_TEXTO.get(estado, estado)}"
        texto(sup, q, rotulo, (X0 + PAD + 4, y + 5), cor=ESTADO_MSG_COR.get(estado, "texto_2"), tam=TAM_PEQ,
              negrito=True)
        # A fonte da tela não tem emoji: some só na exibição (a mensagem enviada continua igual).
        detalhe = str(item.get("erro") or item.get("texto") or "").replace("✅", "").strip()
        texto(sup, q, detalhe.replace("\n", " "), (X0 + PAD + 4, y + 23), cor="texto_2", tam=TAM_PEQ,
              largura_max=LARG - 2 * PAD - 4)
        y += 48


def _aba_mensageiro(sup: pygame.Surface, q: Quadro | None, snapshot: dict[str, Any],
                    estado: EstadoPainel | None = None) -> None:
    estado = estado or EstadoPainel()
    m = snapshot.get("messenger") or {}
    y = CONTEUDO_Y + PAD
    f = fonte(TAM_PEQ + 1, negrito=True)
    medidas = [f.size(rotulo)[0] + 3 * G for _, rotulo in SECOES_MSG]
    extra = (LARG - sum(medidas) - G * (len(SECOES_MSG) - 1)) // len(SECOES_MSG)
    x = X0
    for (chave, rotulo), medida in zip(SECOES_MSG, medidas, strict=True):
        largura = medida + extra
        canal = _canal(m, chave.upper()) if chave in ("telegram", "discord") else {}
        _botao(sup, q, pygame.Rect(x, y, largura, 26), rotulo, "msg_secao", chave, marcado=estado.msg_secao == chave,
               ativo=estado.msg_secao != chave)
        if canal:
            ponto(sup, (x + largura - 7, y + 7), "sucesso" if canal.get("configured") else "texto_2", 3)
        x += largura + G
    y += 26 + 4 * G
    secao = estado.msg_secao
    if secao == "discord":
        _secao_discord(sup, q, y, m)
    elif secao == "enviar":
        _secao_enviar(sup, q, y, m)
    elif secao == "fila":
        _secao_fila(sup, q, y, m)
    else:
        _secao_telegram(sup, q, y, m)


def draw_dashboard(sup: pygame.Surface, snapshot: dict[str, Any], q: Quadro | None = None,
                   estado: EstadoPainel | None = None) -> None:
    """Painel direito com abas."""
    estado = estado or EstadoPainel()

    def desenhar() -> None:
        pygame.draw.rect(sup, COR["fundo"], (PAINEL_X, TOPO_H, PAINEL_W, ALTURA - TOPO_H))
        pygame.draw.line(sup, COR["borda"], (PAINEL_X, TOPO_H), (PAINEL_X, ALTURA), 1)
        _draw_abas(sup, q, estado)
        if estado.aba == "ofertas":
            _aba_ofertas(sup, q, snapshot, estado)
        elif estado.aba == "funil":
            _aba_funil(sup, q, snapshot)
        elif estado.aba == "ia":
            _aba_ia(sup, q, snapshot)
        elif estado.aba == "mensageiro":
            _aba_mensageiro(sup, q, snapshot, estado)
        else:
            _aba_visao(sup, q, snapshot, estado)

    com_regiao(q, "painel", desenhar)


# ===================================================================== barra de ações e chat

def draw_acoes_fundo(sup: pygame.Surface) -> None:
    """Fundo da barra de ferramentas (a barra completa, com botões, é ``barra.py``)."""
    pygame.draw.rect(sup, COR["superficie"], (0, ACOES_Y, MAPA_W, ACOES_H))
    separador(sup, 0, MAPA_W, ACOES_Y + ACOES_H - 1)


def legenda_chat(snapshot: dict[str, Any]) -> str:
    ia = snapshot.get("ia") or {}
    ultimo = ia.get("ultimo")
    if ultimo:
        lat = (ia.get("ultima_latencia_ms") or 0) / 1000
        modelo = ia.get("ultimo_modelo") or ""
        return f"respondido por {NOME_IA.get(ultimo, ultimo)} · {modelo} · {lat:.1f} s".replace(".", ",")
    health = snapshot.get("health") or {}
    return str(health.get("message") or "histórico salvo no seu computador")


def draw_chat_panel(sup: pygame.Surface, messages: list[dict[str, Any]], *, pending: bool = False,
                    q: Quadro | None = None, legenda: str = "", pensando_s: float | None = None) -> None:
    """Histórico do chat (o campo de texto é do pygame_gui)."""

    def desenhar() -> None:
        pygame.draw.rect(sup, COR["superficie"], (0, CHAT_Y, MAPA_W, CHAT_H))
        separador(sup, 0, MAPA_W, CHAT_Y)
        r = texto(sup, q, "Diretor", (PAD, CHAT_Y + 8), cor="texto", tam=TAM_DADO, negrito=True)
        direita = MAPA_W - PAD
        if pending:
            seg = int(pensando_s or 0)
            rp = texto(sup, q, f"pensando · {seg} s", (direita, CHAT_Y + 9), cor="destaque", tam=TAM_PEQ + 1,
                       alinhar="dir")
            spinner(sup, (rp.x - 10, rp.centery), pensando_s or 0.0, raio=5)
            direita = rp.x - 6 * G
        texto(sup, q, legenda, (r.right + 3 * G, CHAT_Y + 10), cor="texto_2", tam=TAM_PEQ,
              largura_max=direita - r.right - 3 * G)
        # Mensagens: as mais novas embaixo, até 3 linhas visíveis.
        f = fonte(TAM_DADO)
        fb = fonte(TAM_DADO, negrito=True)
        largura = MAPA_W - 2 * PAD
        recuo = fb.size("Diretor: ")[0]  # continuação alinhada depois do nome
        # (nome em negrito ou "", texto, cor do nome)
        linhas: list[tuple[str, str, str]] = []
        for msg in messages[-6:]:
            usuario = msg.get("role") == "user"
            nome = "Você" if usuario else "Diretor"
            partes = quebrar_linhas(f, str(msg.get("content", "")), largura - recuo)[:2]
            for i, parte in enumerate(partes):
                linhas.append((nome if i == 0 else "", parte, "destaque" if usuario else "texto"))
        if pending:  # "digitando" com pontinhos animados, sempre na última linha
            n = 1 + int((pensando_s or 0) * 2) % 3
            linhas.append(("Diretor", "digitando" + "." * n, "texto_2"))
        y = CHAT_Y + 32
        for nome, resto, cor in linhas[-3:]:
            if nome:
                texto(sup, q, nome, (PAD, y), cor=cor, tam=TAM_DADO, negrito=True)
            texto(sup, q, resto, (PAD + recuo, y), cor="texto_2" if cor == "texto_2" else "texto", tam=TAM_DADO,
                  largura_max=largura - recuo)
            y += 19

    com_regiao(q, "chat", desenhar)


def draw_toast(sup: pygame.Surface, message: str, *, tone: str = "info", y: int = MAPA_Y + 3 * G) -> None:
    if not message:
        return
    cor = {"info": "destaque", "ok": "sucesso", "warn": "alerta", "error": "erro"}.get(tone, "destaque")
    f = fonte(TAM_DADO)
    linhas = quebrar_linhas(f, message, 560)[:2]
    largura = max(f.size(linha)[0] for linha in linhas) + 6 * G
    altura = 19 * len(linhas) + 4 * G
    rect = pygame.Rect((MAPA_W - largura) // 2, y, largura, altura)
    caixa(sup, rect, fundo="elevada", borda=cor)
    pygame.draw.rect(sup, COR[cor], (rect.x, rect.y + RAIO_TOAST, 3, rect.height - 2 * RAIO_TOAST))
    yy = rect.y + 2 * G
    for linha in linhas:
        texto(sup, None, linha, (rect.x + 3 * G + 2, yy), cor="texto", tam=TAM_DADO)
        yy += 19


RAIO_TOAST = 6


def draw_tooltip(sup: pygame.Surface, conteudo: str, pos: tuple[int, int]) -> None:
    f = fonte(TAM_PEQ + 1)
    linhas = quebrar_linhas(f, conteudo, 320)[:6]
    largura = max(f.size(linha)[0] for linha in linhas) + 4 * G
    altura = 17 * len(linhas) + 2 * G
    x = min(pos[0] + 14, LARGURA - largura - G)
    y = pos[1] + 18
    if y + altura > ALTURA - G:
        y = pos[1] - altura - 6
    rect = pygame.Rect(x, y, largura, altura)
    caixa(sup, rect, fundo="elevada", borda="destaque", raio=6)
    for i, linha in enumerate(linhas):
        texto(sup, None, linha, (x + 2 * G, y + G + i * 17), cor="texto", tam=TAM_PEQ + 1)

