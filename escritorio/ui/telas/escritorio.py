"""Tela Escritório: canvas isométrico com zoom, arrastar, seleção e menu de contexto."""

from __future__ import annotations

from typing import Any

import pygame

from ...orquestrador.nsi_pipeline import AGENTE_POR_ETAPA
from .. import layout, tema, tokens
from ..componentes import Dialogo, badge, botao, estado_vazio, largura_botao, painel
from ..scene import STATUS_TEXTO, OfficeScene
from .base import Contexto, TelaBase

ZOOM_MIN, ZOOM_MAX, ZOOM_PASSO = 0.6, 2.0, 0.1
LIMIAR_ARRASTO = 4
MENU_W, MENU_ITEM_H = 220, 32
TOM_STATUS = {"TRABALHANDO": "sucesso", "REUNIÃO": "alerta", "ESPERANDO APROVAÇÃO": "perigo", "ERRO": "perigo",
              "AGUARDANDO IA": "alerta"}
# Que tipo de relatório "é" de cada agente (os demais abrem o mais recente de qualquer tipo).
RELATORIO_DO_AGENTE = {**{a: "ofertas" for a in AGENTE_POR_ETAPA.values()}, "social": "social_media", "radar": "radar"}


class TelaEscritorio(TelaBase):
    ident = "escritorio"
    titulo = "Escritório"
    icone = "escritorio"

    def __init__(self, cena: OfficeScene | None = None) -> None:
        self.cena = cena or OfficeScene()
        self.superficie = pygame.Surface((self.cena.width, self.cena.height))
        self.zoom = 1.0
        self.pan = [0, 0]
        self.selecionado: str | None = None
        self.menu_agente: str | None = None
        self._menu_rect: pygame.Rect | None = None
        self._arrasto: tuple[int, int, int, int] | None = None  # mouse x,y + pan x,y no início
        self._moveu = False
        self._destino = pygame.Rect(0, 0, 0, 0)
        self._escala = 1.0

    # ------------------------------------------------------------------ geometria

    def _geometria(self, area: pygame.Rect) -> tuple[pygame.Rect, float]:
        ajuste = min(area.width / self.cena.width, area.height / self.cena.height)
        escala = ajuste * self.zoom
        w, h = int(self.cena.width * escala), int(self.cena.height * escala)
        destino = pygame.Rect(0, 0, w, h)
        destino.center = (area.centerx + self.pan[0], area.centery + self.pan[1])
        return destino, escala

    def para_cena(self, pos: tuple[int, int]) -> tuple[int, int]:
        return (int((pos[0] - self._destino.x) / self._escala), int((pos[1] - self._destino.y) / self._escala))

    def para_tela(self, rect: pygame.Rect) -> pygame.Rect:
        return pygame.Rect(self._destino.x + int(rect.x * self._escala), self._destino.y + int(rect.y * self._escala),
                           max(1, int(rect.width * self._escala)), max(1, int(rect.height * self._escala)))

    def agente_em(self, pos: tuple[int, int]) -> str | None:
        alvo = self.para_cena(pos)
        for aid, rect in reversed(self.cena.hitboxes):
            if rect.collidepoint(alvo):
                return aid
        return None

    # ------------------------------------------------------------------ desenho

    def desenhar(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, area: pygame.Rect) -> None:
        servicos = ctx.servicos
        pygame.draw.rect(sup, tokens.COR["fundo"], area)
        destacados = frozenset(a for a in (servicos.nsi.agente_ativo(), servicos.agente_radar_ativo()) if a)
        mouse_cena = self.para_cena(ctx.ui.mouse) if ctx.ui.mouse and area.collidepoint(ctx.ui.mouse) else None
        gorros = frozenset(servicos.config.agentes_com_gorro()) if ctx.natal else frozenset()
        self.cena.draw(self.superficie, servicos.agentes.snapshot_visivel(), selected_id=self.selecionado,
                       mouse_pos=mouse_cena if self._arrasto is None else None, vida=servicos.agentes.vida,
                       agora=ctx.t, destacados=destacados, natal=ctx.natal, gorros=gorros)
        self._destino, self._escala = self._geometria(area)
        anterior = sup.get_clip()
        sup.set_clip(area)
        if self._destino.size == self.superficie.get_size():
            sup.blit(self.superficie, self._destino.topleft)
        else:
            sup.blit(pygame.transform.scale(self.superficie, self._destino.size), self._destino.topleft)
        sup.set_clip(anterior)
        q.rolavel(area, "escritorio:canvas")
        self._flutuantes(sup, q, ctx, area)
        if self.menu_agente is not None:
            self._menu(sup, q, ctx, area)

    def _flutuantes(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, area: pygame.Rect) -> None:
        x, y = area.x + tokens.E4, area.y + tokens.E4
        w = largura_botao("Nova análise NSI", icone_nome="ofertas")
        botao(sup, q, ctx.ui, pygame.Rect(x, y, w, tokens.ALTURA_BOTAO), "Nova análise NSI", "escritorio:nova_nsi",
              variante="primario", icone_nome="ofertas", tooltip="Abre a Análise de Ofertas (Ctrl+N)")
        x += w + tokens.E2
        w2 = largura_botao("Abrir relatórios", icone_nome="relatorios")
        botao(sup, q, ctx.ui, pygame.Rect(x, y, w2, tokens.ALTURA_BOTAO), "Abrir relatórios", "escritorio:relatorios",
              icone_nome="relatorios")
        lado = tokens.ALTURA_BOTAO
        bx = area.right - tokens.E4 - lado
        by = area.bottom - tokens.E4 - lado
        for icone_nome, rotulo, acao in (("centralizar", "Centralizar e zoom 100%", "escritorio:centralizar"),
                                         ("zoom_menos", "Diminuir zoom", "escritorio:zoom_menos"),
                                         ("zoom_mais", "Aumentar zoom", "escritorio:zoom_mais")):
            botao(sup, q, ctx.ui, pygame.Rect(bx, by, lado, lado), rotulo, acao, variante="icone", icone_nome=icone_nome)
            bx -= lado + tokens.E2
        tema.texto(sup, q, f"{round(self.zoom * 100)}%", (bx + lado, by + tokens.E2), cor="texto_suave",
                   tam=tokens.T_LEGENDA, alinhar="dir")

    def _itens_menu(self, ctx: Contexto, aid: str) -> list[tuple[str, str]]:
        agente = ctx.servicos.agentes.agente(aid) or {}
        return [
            ("Ver trabalho atual", "escritorio:ver_trabalho"),
            ("Retomar" if agente.get("paused") else "Pausar", "escritorio:pausar"),
            ("Abrir último relatório", "escritorio:ultimo_relatorio"),
            ("Fechar menu", "escritorio:fechar_menu"),
        ]

    def _menu(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, area: pygame.Rect) -> None:
        aid = self.menu_agente
        assert aid is not None
        dono = next((self.para_tela(r) for a, r in self.cena.hitboxes if a == aid), pygame.Rect(area.center, (1, 1)))
        itens = self._itens_menu(ctx, aid)
        altura = len(itens) * MENU_ITEM_H + 2 * tokens.E1
        rect = layout.posicionar_popup(dono, (MENU_W, altura), area)
        self._menu_rect = rect
        pygame.draw.rect(sup, tokens.SOMBRA, rect.move(0, 3), border_radius=tokens.RAIO_P)
        pygame.draw.rect(sup, tokens.COR["painel_alto"], rect, border_radius=tokens.RAIO_P)
        pygame.draw.rect(sup, tokens.COR["borda"], rect, width=tokens.BORDA, border_radius=tokens.RAIO_P)
        for i, (rotulo, acao) in enumerate(itens):
            r = pygame.Rect(rect.x + tokens.E1, rect.y + tokens.E1 + i * MENU_ITEM_H, rect.width - 2 * tokens.E1,
                            MENU_ITEM_H)
            botao(sup, q, ctx.ui, r, rotulo, acao, aid, variante="fantasma")

    # ------------------------------------------------------------------ painel direito

    def tem_painel_direito(self, ctx: Contexto) -> bool:
        return True

    def desenhar_direito(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, area: pygame.Rect) -> None:
        agente = ctx.servicos.agentes.agente(self.selecionado)
        if agente is None:
            self._resumo(sup, q, ctx, area)
            return
        interno = painel(sup, q, area, str(agente.get("name", self.selecionado)), subtitulo=str(agente.get("role", "")),
                         borda_esquerda=True)
        status = str(agente.get("status", "PARADO"))
        texto_status = "pausado" if agente.get("paused") else STATUS_TEXTO.get(status, status.lower())
        badge(sup, q, (interno.x, interno.y), texto_status, "neutro" if agente.get("paused") else TOM_STATUS.get(status, "neutro"))
        y = interno.y + 34
        tema.texto(sup, q, "Trabalho atual", (interno.x, y), cor="texto_suave", tam=tokens.T_LEGENDA, negrito=True)
        y += tokens.T_LEGENDA + tokens.E2
        f = tema.fonte(tokens.T_CORPO)
        for linha in tema.quebrar_linhas(f, str(agente.get("current_task") or "Sem tarefa no momento."), interno.width)[:4]:
            tema.texto(sup, q, linha, (interno.x, y))
            y += f.get_linesize()
        y += tokens.E4
        bh = tokens.ALTURA_BOTAO
        for rotulo, acao, icone_nome, variante in (
            ("Ver trabalho atual", "escritorio:ver_trabalho", "olho", "secundario"),
            ("Retomar" if agente.get("paused") else "Pausar", "escritorio:pausar",
             "play" if agente.get("paused") else "pausa", "secundario"),
            ("Abrir último relatório", "escritorio:ultimo_relatorio", "relatorios", "secundario"),
            ("Fechar", "escritorio:desselecionar", "fechar", "fantasma"),
        ):
            botao(sup, q, ctx.ui, pygame.Rect(interno.x, y, interno.width, bh), rotulo, acao, self.selecionado,
                  variante=variante, icone_nome=icone_nome)
            y += bh + tokens.E2

    def _resumo(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, area: pygame.Rect) -> None:
        interno = painel(sup, q, area, "Escritório", borda_esquerda=True)
        agentes = ctx.servicos.agentes.agentes()
        contagem: dict[str, int] = {}
        for a in agentes:
            chave = "pausado" if a.get("paused") else STATUS_TEXTO.get(str(a.get("status", "")), "parado")
            contagem[chave] = contagem.get(chave, 0) + 1
        y = interno.y
        tema.texto(sup, q, f"{len(agentes)} agentes", (interno.x, y), tam=tokens.T_SUB, negrito=True)
        y += tokens.T_SUB + tokens.E3
        for chave, n in sorted(contagem.items(), key=lambda kv: -kv[1]):
            tema.texto(sup, q, chave, (interno.x, y), cor="texto_suave")
            tema.texto(sup, q, str(n), (interno.right, y), alinhar="dir", negrito=True)
            y += tokens.T_CORPO + tokens.E2
        estado_vazio(sup, q, pygame.Rect(interno.x, y, interno.width, interno.bottom - y), "Nenhum agente selecionado",
                     "Clique num agente para ver detalhes. Botão direito abre o menu.")

    # ------------------------------------------------------------------ ações

    def acao(self, ctx: Contexto, nome: str, dado: Any) -> bool:
        agentes = ctx.servicos.agentes
        alvo = str(dado) if dado else self.selecionado
        self.menu_agente = None  # qualquer ação fecha o menu de contexto
        if nome == "nova_nsi":
            ctx.ir_para("ofertas")
        elif nome == "relatorios":
            ctx.ir_para("relatorios")
        elif nome == "zoom_mais":
            self.definir_zoom(self.zoom + ZOOM_PASSO)
        elif nome == "zoom_menos":
            self.definir_zoom(self.zoom - ZOOM_PASSO)
        elif nome == "centralizar":
            self.zoom, self.pan = 1.0, [0, 0]
        elif nome == "selecionar":
            self.selecionado = alvo
        elif nome == "desselecionar":
            self.selecionado = None
        elif nome == "pausar" and alvo:
            agentes.pausar_retomar(alvo)
        elif nome == "ver_trabalho" and alvo:
            self._ver_trabalho(ctx, alvo)
        elif nome == "ultimo_relatorio" and alvo:
            self._ultimo_relatorio(ctx, alvo)
        elif nome != "fechar_menu":
            return False
        return True

    def _ver_trabalho(self, ctx: Contexto, aid: str) -> None:
        agente = ctx.servicos.agentes.agente(aid) or {}
        status = "pausado" if agente.get("paused") else STATUS_TEXTO.get(str(agente.get("status", "")), "parado")
        ctx.abrir_dialogo(Dialogo(
            f"{agente.get('name', aid)} — trabalho atual",
            f"Estado: {status}. Função: {agente.get('role', '')}.",
            detalhes=str(agente.get("current_task") or "Sem tarefa no momento."),
            so_fechar=True,
        ))

    def _ultimo_relatorio(self, ctx: Contexto, aid: str) -> None:
        relatorios = ctx.servicos.relatorios
        item = relatorios.ultimo(RELATORIO_DO_AGENTE.get(aid)) or relatorios.ultimo()
        if item is None:
            ctx.avisar("Ainda não há relatórios.", "alerta")
            return
        ctx.servicos.relatorio_selecionado = item.caminho
        ctx.ir_para("relatorios")

    def definir_zoom(self, valor: float) -> None:
        self.zoom = round(max(ZOOM_MIN, min(ZOOM_MAX, valor)), 2)

    def rolar(self, ctx: Contexto, ident: str, passos: int) -> bool:
        if ident != "escritorio:canvas":
            return False
        self.definir_zoom(self.zoom + passos * ZOOM_PASSO)
        return True

    def mouse(self, ctx: Contexto, evento: pygame.event.Event, area: pygame.Rect) -> bool:
        """Arrastar move o canvas; clique simples seleciona; botão direito abre o menu."""
        if evento.type == pygame.MOUSEBUTTONDOWN and area.collidepoint(evento.pos):
            if self.menu_agente is not None and self._menu_rect and not self._menu_rect.collidepoint(evento.pos):
                self.menu_agente = None
                return True
            if evento.button == 1:
                self._arrasto = (evento.pos[0], evento.pos[1], self.pan[0], self.pan[1])
                self._moveu = False
                return True
            if evento.button == 3:
                aid = self.agente_em(evento.pos)
                if aid:
                    self.selecionado = self.menu_agente = aid
                return True
        if evento.type == pygame.MOUSEMOTION and self._arrasto is not None:
            mx, my, px, py = self._arrasto
            dx, dy = evento.pos[0] - mx, evento.pos[1] - my
            if abs(dx) + abs(dy) >= LIMIAR_ARRASTO:
                self._moveu = True
            if self._moveu:
                self.pan = [px + dx, py + dy]
            return True
        if evento.type == pygame.MOUSEBUTTONUP and evento.button == 1 and self._arrasto is not None:
            self._arrasto = None
            if not self._moveu and area.collidepoint(evento.pos):
                self.selecionado = self.agente_em(evento.pos)
            return True
        return False
