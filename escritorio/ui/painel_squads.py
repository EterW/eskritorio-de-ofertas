"""Painel de Squads (abre pelo botão "Squads" da barra).

À esquerda, a lista de squads; à direita, o squad escolhido: desenho do Arquiteto,
etapas com o estado de cada uma, a pergunta do checkpoint com Aprovar / Refazer /
Parar e uma prévia do último resultado.
"""

from __future__ import annotations

from typing import Any

import pygame

from .barra import icone
from .tema import (
    COR,
    G,
    PAD,
    TAM_DADO,
    TAM_PEQ,
    TAM_SUB,
    Quadro,
    caixa,
    com_regiao,
    fonte,
    quebrar_linhas,
    separador,
    texto,
)

PAINEL_SQUADS = pygame.Rect(36, 96, 848, 552)
LISTA_W = 248
ESTADO_TEXTO = {
    "aguardando_design": ("aprovar desenho", "alerta"),
    "rodando": ("trabalhando", "destaque"),
    "aguardando_aprovacao": ("esperando você", "alerta"),
    "concluido": ("concluído", "sucesso"),
    "parado": ("parado", "texto_2"),
    "erro": ("parou com erro", "erro"),
}
COR_ETAPA = {"feita": "sucesso", "rodando": "destaque", "aguardando": "alerta", "erro": "erro", "pendente": "texto_2"}


def icone_etapa(sup: pygame.Surface, estado: str, centro: tuple[int, int]) -> None:
    """Desenhado à mão (a fonte não tem todos os símbolos): ✓ feita, ● rodando, ‖ esperando, × erro, ○ pendente."""
    x, y = centro
    cor = COR[COR_ETAPA.get(estado, "texto_2")]
    if estado == "feita":
        pygame.draw.lines(sup, cor, False, [(x - 5, y), (x - 1, y + 4), (x + 6, y - 4)], 2)
    elif estado == "rodando":
        pygame.draw.circle(sup, cor, centro, 5)
    elif estado == "aguardando":
        pygame.draw.rect(sup, cor, (x - 4, y - 5, 3, 10))
        pygame.draw.rect(sup, cor, (x + 1, y - 5, 3, 10))
    elif estado == "erro":
        pygame.draw.line(sup, cor, (x - 4, y - 4), (x + 4, y + 4), 2)
        pygame.draw.line(sup, cor, (x + 4, y - 4), (x - 4, y + 4), 2)
    else:
        pygame.draw.circle(sup, cor, centro, 5, 1)


def _botao(sup: pygame.Surface, q: Quadro | None, rect: pygame.Rect, rotulo: str, acao: str, dado: Any,
           *, principal: bool = False, tooltip: str = "") -> None:
    if principal:
        pygame.draw.rect(sup, COR["destaque"], rect, border_radius=6)
        texto(sup, q, rotulo, (rect.centerx, rect.y + 5), cor=COR["fundo"], tam=TAM_DADO, negrito=True,
              alinhar="centro")
    else:
        caixa(sup, rect, fundo="hover", borda="borda", raio=6)
        texto(sup, q, rotulo, (rect.centerx, rect.y + 5), cor="texto", tam=TAM_DADO, alinhar="centro")
    if q is not None:
        q.clicavel(rect, acao, dado)
        if tooltip:
            q.tooltip(rect, tooltip)


def _selo(sup: pygame.Surface, q: Quadro | None, rotulo: str, cor: str, topo_dir: tuple[int, int]) -> None:
    f = fonte(TAM_PEQ, negrito=True)
    w = f.size(rotulo.upper())[0] + 3 * G
    r = pygame.Rect(topo_dir[0] - w, topo_dir[1], w, 20)
    fundo = tuple(int(COR[cor][k] * 0.22 + COR["elevada"][k] * 0.78) for k in range(3))
    pygame.draw.rect(sup, fundo, r, border_radius=10)
    pygame.draw.rect(sup, COR[cor], r, 1, border_radius=10)
    texto(sup, q, rotulo.upper(), (r.centerx, r.y + 3), cor=cor, tam=TAM_PEQ, negrito=True, alinhar="centro")


def squad_escolhido(snapshot: dict[str, Any], sid: str | None) -> dict[str, Any] | None:
    lista = (snapshot.get("squads") or {}).get("lista") or []
    return next((s for s in lista if s["id"] == sid), lista[0] if lista else None)


def draw_squads(sup: pygame.Surface, q: Quadro | None, snapshot: dict[str, Any], sid: str | None) -> None:
    def desenhar() -> None:
        veu = pygame.Surface(sup.get_size(), pygame.SRCALPHA)
        veu.fill((0, 0, 0, 120))
        sup.blit(veu, (0, 0))
        r = PAINEL_SQUADS
        caixa(sup, r, fundo="elevada", borda="destaque", raio=10)
        if q is not None:
            q.clicavel(r, "nada", None)
        icone(sup, "grupo", (r.x + PAD + 8, r.y + PAD + 10), COR["destaque"])
        texto(sup, q, "Squads", (r.x + PAD + 24, r.y + PAD - 1), cor="texto", tam=TAM_SUB, negrito=True)
        texto(sup, q, "Equipes que trabalham em sequência e param para você aprovar",
              (r.x + PAD + 96, r.y + PAD + 3), cor="texto_2", tam=TAM_PEQ + 1)
        fechar = pygame.Rect(r.right - PAD - 80, r.y + PAD - 4, 80, 28)
        _botao(sup, q, fechar, "Fechar", "squads_fechar", None)
        novo = pygame.Rect(fechar.x - 2 * G - 120, fechar.y, 120, 28)
        _botao(sup, q, novo, "Novo squad", "preencher", "/squad ", principal=True,
               tooltip="Descreva no chat o que você quer. Ex.: /squad anúncios para a melhor oferta")
        topo = r.y + PAD + 36
        separador(sup, r.x + PAD, r.right - PAD, topo)

        lista = (snapshot.get("squads") or {}).get("lista") or []
        atual = squad_escolhido(snapshot, sid)
        # --------------------------------------------------- lista
        x0, y = r.x + PAD, topo + 3 * G
        if not lista:
            for i, linha in enumerate((
                    "Nenhum squad ainda.", "",
                    "Clique em Novo squad ou escreva no chat:",
                    "/squad anúncios para a melhor oferta",
                    "/squad validar se a oferta vale a pena",
                    "/squad roteiros de Reels para o nicho",
                    "/squad mensagens de lançamento no WhatsApp")):
                texto(sup, q, linha, (x0, y + i * 22), cor="texto" if i == 0 else "texto_2",
                      negrito=i == 0, tam=TAM_DADO)
        for s in lista[:8]:
            item = pygame.Rect(x0, y, LISTA_W, 50)
            marcado = atual is not None and s["id"] == atual["id"]
            caixa(sup, item, fundo="hover" if marcado else "superficie", borda="destaque" if marcado else "borda", raio=6)
            texto(sup, q, s["nome"], (item.x + 10, item.y + 6), cor="texto", tam=TAM_DADO, negrito=True,
                  largura_max=LISTA_W - 20)
            rotulo, cor = ESTADO_TEXTO.get(s["estado"], (s["estado"], "texto_2"))
            pygame.draw.circle(sup, COR[cor], (item.x + 14, item.y + 34), 4)
            texto(sup, q, f"{rotulo} · {s['criado_em']}", (item.x + 24, item.y + 27), cor=cor, tam=TAM_PEQ + 1,
                  largura_max=LISTA_W - 34)
            if q is not None:
                q.clicavel(item, "squad_sel", s["id"])
            y += 56
        if not atual:
            return
        # --------------------------------------------------- detalhe
        dx = r.x + PAD + LISTA_W + 4 * G
        dw = r.right - PAD - dx
        y = topo + 3 * G
        texto(sup, q, atual["nome"], (dx, y), cor="texto", tam=TAM_SUB, negrito=True, largura_max=dw - 160)
        rotulo, cor = ESTADO_TEXTO.get(atual["estado"], (atual["estado"], "texto_2"))
        _selo(sup, q, rotulo, cor, (r.right - PAD, y + 2))
        y += 26
        texto(sup, q, f"Pedido: {atual['pedido'] or 'melhor oferta do dia'}", (dx, y), cor="texto_2", tam=TAM_DADO,
              largura_max=dw)
        y += 26

        sid_ = atual["id"]
        estado = atual["estado"]
        if estado in ("aguardando_design", "aguardando_aprovacao", "erro"):
            caixa_h = 64
            alerta = pygame.Rect(dx, y, dw, caixa_h)
            caixa(sup, alerta, fundo="superficie", borda="erro" if estado == "erro" else "alerta", raio=8)
            pergunta = atual["motivo"] if estado == "erro" else atual["pergunta"]
            texto(sup, q, pergunta, (dx + PAD, y + 8), cor="texto", tam=TAM_DADO, negrito=True,
                  largura_max=dw - 2 * PAD)
            by = y + 32
            if estado == "erro":
                _botao(sup, q, pygame.Rect(dx + PAD, by, 130, 26), "Tentar de novo", "squad",
                       ("squad_aprovar", sid_), principal=True)
            else:
                _botao(sup, q, pygame.Rect(dx + PAD, by, 110 if estado == "aguardando_aprovacao" else 160, 26),
                       "Aprovar" if estado == "aguardando_aprovacao" else "Aprovar e começar", "squad",
                       ("squad_aprovar", sid_), principal=True,
                       tooltip="Segue para a próxima etapa. Para comentar junto: /aprovar <comentário>")
                if estado == "aguardando_aprovacao":
                    _botao(sup, q, pygame.Rect(dx + PAD + 118, by, 110, 26), "Refazer…", "preencher",
                           f"/refazer {sid_} ", tooltip="Escreva no chat o que mudar e aperte Enter.")
            _botao(sup, q, pygame.Rect(alerta.right - PAD - 80, by, 80, 26), "Parar", "squad", ("squad_parar", sid_))
            y += caixa_h + 3 * G

        if estado == "aguardando_design" and atual.get("desenho"):
            texto(sup, q, "DESENHO DO ARQUITETO", (dx, y), cor="destaque", tam=TAM_PEQ, negrito=True)
            y += 18
            for linha in atual["desenho"].splitlines()[1:]:
                texto(sup, q, linha, (dx, y), cor="texto", tam=TAM_DADO, largura_max=dw)
                y += 20
            return

        texto(sup, q, "ETAPAS", (dx, y), cor="destaque", tam=TAM_PEQ, negrito=True)
        y += 18
        for e in atual["etapas"]:
            icone_etapa(sup, e["estado"], (dx + 7, y + 9))
            titulo = e["titulo"] if e["tipo"] == "trabalho" else f"Você: {e['titulo']}"
            texto(sup, q, titulo, (dx + 20, y), cor="texto" if e["estado"] != "pendente" else "texto_2",
                  tam=TAM_DADO, largura_max=dw - 150)
            if e["agente"]:
                texto(sup, q, e["agente"], (r.right - PAD, y), cor="texto_2", tam=TAM_PEQ + 1, alinhar="dir",
                      largura_max=140)
            y += 20

        feitas = [e for e in atual["etapas"] if e["tipo"] == "trabalho" and e["saida"]]
        if feitas:
            ultima = feitas[-1]
            y += G
            texto(sup, q, f"ÚLTIMO RESULTADO · {ultima['titulo'].upper()}", (dx, y), cor="destaque", tam=TAM_PEQ,
                  negrito=True, largura_max=dw)
            y += 18
            area = pygame.Rect(dx, y, dw, r.bottom - PAD - 22 - y)
            caixa(sup, area, fundo="superficie", borda="borda", raio=6)
            f = fonte(TAM_PEQ + 1)
            linhas: list[str] = []
            for paragrafo in ultima["saida"].splitlines():
                linhas.extend(quebrar_linhas(f, paragrafo, dw - 2 * PAD) if paragrafo.strip() else [""])
            cabem = max(1, (area.height - 12) // 17)
            for i, linha in enumerate(linhas[:cabem]):
                texto(sup, q, linha, (dx + PAD, area.y + 6 + i * 17), cor="texto", tam=TAM_PEQ + 1)
            if len(linhas) > cabem and q is not None:
                q.tooltip(area, "Texto completo no arquivo do squad (relatorios/squads).")
            if ultima.get("removidas"):
                texto(sup, q, f"{ultima['removidas']} linha(s) cortada(s): citavam números fora dos dados.",
                      (dx, r.bottom - PAD - 18), cor="alerta", tam=TAM_PEQ)
        if atual.get("arquivo"):
            texto(sup, q, f"Arquivo: {atual['arquivo']}", (r.x + PAD, r.bottom - PAD - 18), cor="texto_2",
                  tam=TAM_PEQ, largura_max=LISTA_W)
        else:
            texto(sup, q, "Inspirado no opensquad (MIT)", (r.x + PAD, r.bottom - PAD - 18), cor="texto_2", tam=TAM_PEQ)

    com_regiao(q, "squads", desenhar)
