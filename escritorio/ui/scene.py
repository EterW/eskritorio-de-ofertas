"""Cena do escritório em pixel art, desenhada por código (sem assets externos).

Ordem de desenho por profundidade (pintor): tudo que tem "pé" no chão é
ordenado pelo y. Quem está sentado fica atrás da mesa; quem passa na frente
da mesa aparece na frente dela.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

import pygame

from . import moveis, natal, tema
from .planta import (
    JANELA_DX,
    JANELA_Y,
    PAINEL_METAS_X,
    PAINEL_RELOGIO_X,
    PAREDE_PASSO,
    PAREDE_X0,
    ARQUIVOS,
    BEBEDOURO,
    COPA_BALCAO,
    ESTANTE_DIRETOR,
    ESTANTE_ENTRADA,
    IMPRESSORA,
    MESINHA,
    SOFA,
    LUGARES_REUNIAO,
    MESA_DIRETOR,
    MESA_REUNIAO,
    PLANTAS,
    PORTA_DIRETOR,
    PORTA_REUNIAO,
    PORTA_SAIDA,
    SALA_DIRETOR,
    SALA_REUNIAO,
    mesas,
)
from .sprites.gerador import ESCALA, QH, QW, Sprites, indice_quadro
from .tema import COLORS, draw_panel, draw_text, wrap_lines
from .vida import Ator, VidaEscritorio, assento

# Parte da cena que aparece na janela (o topo do muro fica atrás da barra superior).
CENA_RECORTE_Y = 40
# Limite inferior para rótulos (abaixo disso a barra de ações cobriria o texto).
ROTULO_Y_MAX = CENA_RECORTE_Y + tema.MAPA_H - 2

SPRITE_W, SPRITE_H = QW * ESCALA, QH * ESCALA
MADEIRA = (120, 86, 62)
MADEIRA_ESCURA = (82, 58, 44)
MADEIRA_CLARA = (148, 108, 78)
CADEIRA = (58, 66, 88)
TELA_ACESA = (86, 214, 214)
TELA_APAGADA = (34, 42, 56)
STATUS_TEXTO = {
    "TRABALHANDO": "trabalhando", "REUNIÃO": "em reunião", "ESPERANDO APROVAÇÃO": "aguardando você",
    "PARADO": "parado", "ERRO": "com erro", "AGUARDANDO IA": "aguardando IA",
}
COR_STATUS = {"TRABALHANDO": "sucesso", "REUNIÃO": "alerta", "ESPERANDO APROVAÇÃO": "erro", "ERRO": "erro"}
# Decoração da parede: um painel vira relógio, outro vira cartaz de metas (o resto são janelas).
# Balão de fala: (fundo, borda, espessura). Discussão = amarelo; briga = vermelho.
BALAO_TOM = {
    "normal": ((246, 248, 250), (40, 48, 64), 1),
    "discussao": ((255, 243, 214), (210, 150, 40), 2),
    "briga": ((255, 226, 222), (220, 70, 60), 2),
}
HALO_VELOCIDADE = 5.0
HALO_MARGEM = 6
HALO_ALFA_MIN, HALO_ALFA_MAX = 90, 230
RELOGIO_XY = (PAINEL_RELOGIO_X + 31, 72)


PAUSAS = ("cafe", "telefone", "alongar", None)
PAUSA_BLOCO_S = 25


def pausa_sentado(ator: Ator, t: float) -> str | None:
    """Quem está sentado e PARADO não fica estátua: café, telefone ou alongar.

    Alterna a cada ~25 s, com um desvio por agente (nem todos fazem o mesmo ao mesmo tempo).
    """
    if not ator.sentado or ator.paused or ator.status != "PARADO" or ator.fala is not None:
        return None
    desvio = sum(map(ord, ator.id))
    bloco = int((t + desvio) // PAUSA_BLOCO_S)
    return PAUSAS[(bloco + desvio) % len(PAUSAS)]


ICONE_RAIO = 9
PILULA_W, PILULA_H = 56, 16


def area_icone_estado(x: int, y: int, *, pausado: bool, status: str) -> pygame.Rect | None:
    """Onde fica o ícone acima da cabeça (pausado, esperando você, aguardando IA, erro), ou None."""
    topo = y - SPRITE_H - 2
    if pausado:
        rect = pygame.Rect(0, 0, PILULA_W, PILULA_H)
    elif status in ("ESPERANDO APROVAÇÃO", "AGUARDANDO IA", "ERRO"):
        rect = pygame.Rect(0, 0, 2 * ICONE_RAIO, 2 * ICONE_RAIO)
    else:
        return None
    rect.center = (x, topo)
    return rect


CORPO_MARGEM_X, CORPO_MARGEM_Y = 12, 6  # o quadro do sprite tem margem transparente em volta do boneco


def area_corpo(x: int, y: int) -> pygame.Rect:
    """Onde o boneco desenhado em (x, y) realmente aparece (sem a margem transparente do quadro)."""
    return pygame.Rect(x - SPRITE_W // 2, y - SPRITE_H + 2, SPRITE_W, SPRITE_H).inflate(-CORPO_MARGEM_X,
                                                                                        -CORPO_MARGEM_Y)


def posicionar_rotulos(agentes: list[dict[str, Any]],
                       obstaculos: list[pygame.Rect] | tuple[pygame.Rect, ...] = ()) -> dict[str, pygame.Rect]:
    """Calcula onde fica o rótulo (nome + cargo) de cada agente sem sobrepor.

    Começa logo abaixo do boneco; se colidir com um rótulo já posicionado, com
    um ícone de estado (``obstaculos``) ou passar do limite inferior, tenta
    deslocar para os lados e depois para cima.
    """
    fn = tema.fonte(tema.TAM_PEQ, negrito=True)
    fr = tema.fonte(tema.TAM_PEQ)
    colocados: dict[str, pygame.Rect] = {}
    corpos = {str(a.get("id", "")): area_corpo(int(a.get("x", 0)), int(a.get("y", 0))) for a in agentes}
    ordem = sorted(agentes, key=lambda a: (int(a.get("y", 0)), int(a.get("x", 0))))
    for agente in ordem:
        x, y = int(agente.get("x", 0)), int(agente.get("y", 0))
        nome = str(agente.get("name", agente.get("id", "")))
        cargo = str(agente.get("role", ""))
        w = min(110, max(fn.size(nome)[0], fr.size(cargo)[0]) + 4) + 8
        h = 28
        tentativas = [(0, 18), (-w // 2 - 10, 18), (w // 2 + 10, 18), (0, 32), (-w // 2 - 10, 32),
                      (w // 2 + 10, 32), (-w // 2 - 14, -6), (w // 2 + 14, -6), (0, 46), (-w // 2 - 10, 46),
                      (w // 2 + 10, 46), (0, -h - 58)]
        dono = str(agente.get("id", ""))

        def livre(rect: pygame.Rect) -> bool:
            return (not any(rect.colliderect(o) for o in colocados.values())
                    and not any(rect.colliderect(o) for o in obstaculos)
                    and not any(rect.colliderect(c) for aid, c in corpos.items() if aid != dono))

        escolhido = None
        for dx, dy in tentativas:
            rect = pygame.Rect(x + dx - w // 2, y + dy, w, h)
            if rect.bottom <= ROTULO_Y_MAX and livre(rect):
                escolhido = rect
                break
        if escolhido is None:  # último recurso: empurra até ficar livre
            rect = pygame.Rect(x - w // 2, min(y + 18, ROTULO_Y_MAX - h), w, h)
            for _ in range(40):
                if livre(rect):
                    break
                rect.y -= h // 2
            escolhido = rect
        colocados[dono] = escolhido
    return colocados


class OfficeScene:
    """Desenha o escritório e devolve as áreas clicáveis dos agentes."""

    def __init__(self, width: int = tema.MAPA_W, height: int = CENA_RECORTE_Y + tema.MAPA_H) -> None:
        self.width = width
        self.height = height
        self.hitboxes: list[tuple[str, pygame.Rect]] = []
        self.sprites = Sprites()
        self._fundo: pygame.Surface | None = None
        self._fundo_chave: tuple[Any, ...] | None = None
        self._t_atual = 0.0
        # Relógio usado para janelas/relógio de parede (os testes fixam um horário).
        self.relogio: Callable[[], datetime] = datetime.now
        self._vida_interna: VidaEscritorio | None = None
        # Agentes em destaque (ex.: quem está na etapa atual da análise de ofertas).
        self._destacados: frozenset[str] = frozenset()
        # Modo Natal: decoração e gorros criados só na primeira vez que o modo liga.
        self._natal = False
        self._gorros_natal: frozenset[str] = frozenset()
        self._decoracao: natal.DecoracaoNatal | None = None
        self._gorros: natal.Gorros | None = None

    # ------------------------------------------------------------------ API

    def draw(
        self,
        surface: pygame.Surface,
        snapshot: dict[str, Any],
        *,
        selected_id: str | None = None,
        mouse_pos: tuple[int, int] | None = None,
        vida: VidaEscritorio | None = None,
        agora: float | None = None,
        destacados: frozenset[str] = frozenset(),
        natal: bool = False,
        gorros: frozenset[str] = frozenset(),
    ) -> list[tuple[str, pygame.Rect]]:
        agentes = snapshot.get("agents", []) or []
        if vida is None:
            # Sem vida externa (prints, testes): cada agente já no lugar do seu estado.
            if self._vida_interna is None:
                self._vida_interna = VidaEscritorio()
            vida = self._vida_interna
            vida.sincronizar(agentes)
            for ator in vida.atores.values():
                alvo = vida.destino_por_status(ator)
                ator.x, ator.y = float(alvo[0]), float(alvo[1])
                ator.destino, ator.caminho, ator.andando = alvo, [], False
        t = time.monotonic() if agora is None else agora
        self._t_atual = t
        self.hitboxes = []
        surface.blit(self._fundo_estatico(), (0, 0))
        self._natal, self._gorros_natal = natal, gorros
        if natal:
            self._deco().desenhar_fundo(surface, t)
        self._draw_whiteboard(surface, snapshot)
        moveis.relogio_parede(surface, RELOGIO_XY[0], RELOGIO_XY[1], self.relogio())
        self._destacados = destacados
        self._draw_profundidade(surface, snapshot, vida, t, selected_id, mouse_pos)
        return list(self.hitboxes)

    # ------------------------------------------------------------------ fundo (cache)

    def _deco(self) -> natal.DecoracaoNatal:
        if self._decoracao is None:
            self._decoracao = natal.DecoracaoNatal(self.width)
        return self._decoracao

    def _gorro(self) -> natal.Gorros:
        if self._gorros is None:
            self._gorros = natal.Gorros(self.sprites.escala)
        return self._gorros

    def _fundo_estatico(self) -> pygame.Surface:
        periodo = moveis.periodo_do_dia(self.relogio().hour)
        chave = (self.width, self.height, periodo)
        if self._fundo is None or self._fundo_chave != chave:
            fundo = pygame.Surface((self.width, self.height))
            self._draw_floor(fundo)
            self._draw_walls(fundo, periodo)
            self._draw_rooms(fundo)
            moveis.tapetes(fundo)
            self._draw_door(fundo)
            self._draw_files(fundo)
            self._fundo, self._fundo_chave = fundo, chave
        return self._fundo

    def _draw_floor(self, surface: pygame.Surface) -> None:
        for y in range(self.height):
            ratio = y / max(1, self.height)
            color = (int(21 + 9 * ratio), int(29 + 12 * ratio), int(45 + 13 * ratio))
            pygame.draw.line(surface, color, (0, y), (self.width, y))
        center_x = center_y = 330
        tile_w, tile_h = 76, 38
        for row in range(-4, 8):
            for column in range(-6, 9):
                x = center_x + (column - row) * tile_w // 2
                y = center_y + (column + row) * tile_h // 2
                points = [(x, y - tile_h // 2), (x + tile_w // 2, y), (x, y + tile_h // 2), (x - tile_w // 2, y)]
                color = COLORS["floor_a"] if (row + column) % 2 == 0 else COLORS["floor_b"]
                pygame.draw.polygon(surface, color, points)
                pygame.draw.polygon(surface, (47, 75, 96), points, 1)

    def _draw_walls(self, surface: pygame.Surface, periodo: str = "dia") -> None:
        pygame.draw.rect(surface, (21, 29, 45), (0, 0, self.width, 156))
        for x in range(PAREDE_X0, self.width - PAREDE_X0, PAREDE_PASSO):
            pygame.draw.rect(surface, COLORS["wall"], (x, 30, 62, 120))
            pygame.draw.line(surface, (62, 78, 105), (x, 30), (x, 150))
            if x == PAINEL_METAS_X:
                moveis.quadro_metas(surface, x + 8, 50)
            elif x != PAINEL_RELOGIO_X:
                moveis.janela(surface, x + JANELA_DX, JANELA_Y, periodo)
        pygame.draw.rect(surface, (40, 52, 74), (0, 150, self.width, 6))        # rodapé

    def _sala(self, surface: pygame.Surface, sala: pygame.Rect, porta: pygame.Rect,
              piso: tuple[int, int, int], borda: tuple[int, int, int], titulo: str, cor_titulo: str) -> None:
        pygame.draw.rect(surface, piso, sala)
        pygame.draw.rect(surface, borda, sala, 4)
        pygame.draw.rect(surface, piso, porta.clip(sala.inflate(2, 2)))          # abertura da porta
        draw_text(surface, titulo, (sala.x + 14, sala.y + 10), color=cor_titulo, size=13)

    def _draw_rooms(self, surface: pygame.Surface) -> None:
        self._sala(surface, SALA_REUNIAO, PORTA_REUNIAO, (34, 51, 67), (65, 100, 111), "REUNIÃO", "yellow")
        for offset in (-36, 0, 36):  # telas na parede da sala de reunião
            pygame.draw.rect(surface, (57, 69, 88), (721 + offset, 104, 22, 16), border_radius=2)
            pygame.draw.rect(surface, COLORS["screen"], (723 + offset, 106, 18, 11))
        self._sala(surface, SALA_DIRETOR, PORTA_DIRETOR, (35, 47, 68), (70, 88, 117), "DIRETOR", "cyan")
        pygame.draw.rect(surface, (52, 40, 60), (700, 525, 120, 50), border_radius=6)  # tapete
        pygame.draw.rect(surface, (74, 56, 84), (704, 529, 112, 42), 2, border_radius=6)

    def _draw_files(self, surface: pygame.Surface) -> None:
        draw_panel(surface, ARQUIVOS, fill=(43, 49, 63), border=(79, 88, 106), width=1)
        draw_text(surface, "ARQUIVOS", (39, 435), color="muted", size=11)
        for row in range(4):
            for column in range(3):
                color = (170 + column * 10, 118 + row * 9, 68)
                pygame.draw.rect(surface, color, (38 + column * 27, 458 + row * 23, 22, 18))
                pygame.draw.rect(surface, (221, 185, 98), (42 + column * 27, 462 + row * 23, 14, 3))

    def _draw_door(self, surface: pygame.Surface) -> None:
        draw_panel(surface, PORTA_SAIDA, fill=(87, 58, 47), border=(194, 130, 82), width=2)
        pygame.draw.rect(surface, (39, 38, 43), (28, 256, 20, 25))
        pygame.draw.rect(surface, COLORS["cyan"], (46, 292, 4, 4))
        draw_text(surface, "SAÍDA", (19, 333), color="muted", size=10)

    def _draw_whiteboard(self, surface: pygame.Surface, snapshot: dict[str, Any]) -> None:
        board = pygame.Rect(272, 74, 255, 102)
        draw_panel(surface, board, fill=(218, 226, 223), border=(108, 135, 145), width=4)
        draw_text(surface, "OFERTA DO DIA", (285, 84), color=(40, 72, 88), size=15)
        ofertas = list((snapshot.get("pipeline") or {}).get("offers") or [])
        reais = [o for o in ofertas if "[SIMULADO]" not in str(o.get("name", ""))]
        candidatas = reais or ofertas
        if candidatas:
            melhor = max(candidatas, key=lambda o: o.get("score", 0))
            nome = str(melhor.get("name", "")).replace("[SIMULADO]", "").strip()
            f = tema.fonte(tema.TAM_DADO, negrito=True)
            nome, _ = tema.texto_ajustado(f, nome, board.width - 26)
            surface.blit(f.render(nome, True, (40, 60, 72)), (285, 110))
            selo = "simulada" if not reais else "real"
            info = f"score {int(melhor.get('score', 0))} · {selo}"
            surface.blit(tema.fonte(tema.TAM_PEQ).render(info, True, (65, 88, 99)), (285, 132))
        else:
            surface.blit(tema.fonte(tema.TAM_DADO).render("Nenhuma oferta ainda", True, (65, 88, 99)), (285, 112))
        pygame.draw.rect(surface, (218, 91, 80), (285, 155, 15, 5))
        pygame.draw.rect(surface, (66, 148, 190), (307, 155, 15, 5))

    # ------------------------------------------------------------------ profundidade

    def _draw_profundidade(self, surface: pygame.Surface, snapshot: dict[str, Any], vida: VidaEscritorio,
                           t: float, selected_id: str | None, mouse_pos: tuple[int, int] | None) -> None:
        itens: list[tuple[float, int, Callable[[], None]]] = []

        def add(y: float, fn: Callable[[], None]) -> None:
            itens.append((y, len(itens), fn))

        sentados = {a.id for a in vida.atores.values() if a.sentado}
        trabalhando = {a.id for a in vida.atores.values() if a.sentado and a.status == "TRABALHANDO" and not a.paused}

        for indice, (aid, mesa) in enumerate(mesas().items()):
            sx, sy = mesa.x + 30, mesa.y + 2  # cadeira atrás do tampo (vale também para mesa vaga)
            add(sy - 1, lambda sx=sx, sy=sy: self._cadeira(surface, sx, sy))
            add(mesa.bottom, lambda m=mesa, a=aid: self._mesa(surface, m, a in trabalhando, t, a in sentados))
            if self._natal:
                add(mesa.bottom, lambda m=mesa, i=indice: self._deco().desenhar_mesa(surface, m, i))
        if self._natal:
            add(natal.PEGADA_ARVORE.bottom, lambda: self._deco().desenhar_arvore(surface, t))
        dx_, dy_ = assento("diretor")
        add(dy_ - 1, lambda: self._cadeira(surface, dx_, dy_, grande=True))
        add(MESA_DIRETOR.bottom, lambda: self._mesa_diretor(surface, "diretor" in trabalhando))
        add(MESA_REUNIAO.bottom, lambda: self._mesa_reuniao(surface))
        for lx, ly in LUGARES_REUNIAO:
            add(ly - 1, lambda lx=lx, ly=ly: self._banco(surface, lx, ly))
        for px, py in PLANTAS:
            add(py + 6, lambda px=px, py=py: self._planta(surface, px, py))
        add(COPA_BALCAO.bottom, lambda: moveis.copa(surface, t))
        add(BEBEDOURO.bottom, lambda: moveis.bebedouro(surface, t))
        add(ESTANTE_ENTRADA.bottom, lambda: moveis.estante(surface, ESTANTE_ENTRADA))
        add(ESTANTE_DIRETOR.bottom, lambda: moveis.estante(surface, ESTANTE_DIRETOR, altura=46))
        add(IMPRESSORA.bottom, lambda: moveis.impressora(surface, t))
        add(MESINHA.bottom, lambda: moveis.mesinha(surface))
        add(SOFA.bottom, lambda: moveis.sofa(surface))

        agentes = {aid: dict(d) for aid, d in vida.ultimos_dados.items()}  # quem está saindo mantém o nome
        for a in snapshot.get("agents", []) or []:
            agentes[str(a.get("id"))] = a
        for ator in vida.atores.values():
            _, y = ator.pos_desenho()
            add(y, lambda at=ator: self._agente(surface, at, selected_id))

        for _, _, fn in sorted(itens, key=lambda item: (item[0], item[1])):
            fn()

        # Por cima de tudo: rótulos, ícones de estado e balões de fala.
        icones = [r for a in vida.atores.values()
                  if (r := area_icone_estado(*a.pos_desenho(), pausado=a.paused, status=a.status)) is not None]
        rotulos = posicionar_rotulos([
            {**agentes.get(a.id, {}), "id": a.id, "x": a.pos_desenho()[0], "y": a.pos_desenho()[1]}
            for a in vida.atores.values()
        ], icones)
        for ator in vida.atores.values():
            self._rotulo(surface, ator, agentes.get(ator.id, {}), rotulos.get(ator.id), ator.id == selected_id)
            self._icone_estado(surface, ator, t)
        for ator in vida.atores.values():
            if ator.fala is not None:
                self._balao(surface, ator, ator.fala.texto, getattr(ator.fala, "tom", "normal"))
        if mouse_pos is not None:
            for aid, rect in reversed(self.hitboxes):
                if rect.collidepoint(mouse_pos):
                    dados = agentes.get(aid, {})
                    estado = "pausado" if dados.get("paused") else STATUS_TEXTO.get(str(dados.get("status", "")), "")
                    self._dica(surface, f"{dados.get('name', aid)} · {estado}", mouse_pos)
                    break

    # ------------------------------------------------------------------ móveis

    def _cadeira(self, s: pygame.Surface, x: int, y: int, grande: bool = False) -> None:
        w = 28 if grande else 24
        pygame.draw.rect(s, CADEIRA, (x - w // 2, y - 42, w, 26), border_radius=5)
        pygame.draw.rect(s, (44, 50, 68), (x - w // 2, y - 42, w, 26), 2, border_radius=5)

    def _mesa(self, s: pygame.Surface, mesa: pygame.Rect, acesa: bool, t: float, ocupada: bool) -> None:
        pygame.draw.rect(s, MADEIRA_CLARA, (mesa.x, mesa.y - 4, mesa.width, 12), border_radius=2)
        pygame.draw.rect(s, MADEIRA, (mesa.x, mesa.y + 8, mesa.width, 10))
        pygame.draw.rect(s, MADEIRA_ESCURA, (mesa.x, mesa.y + 18, mesa.width, 2))
        pygame.draw.rect(s, MADEIRA_ESCURA, (mesa.x + 3, mesa.y + 20, 4, 6))
        pygame.draw.rect(s, MADEIRA_ESCURA, (mesa.right - 7, mesa.y + 20, 4, 6))
        # Monitor no canto esquerdo, com a tela virada para quem olha: acende quando o dono trabalha.
        mx, my = mesa.x + 3, mesa.y - 24
        pygame.draw.rect(s, (24, 28, 38), (mx, my, 22, 18), border_radius=2)
        if acesa:
            brilho = TELA_ACESA if int(t * 3 + mesa.x) % 7 else (130, 236, 226)
            pygame.draw.rect(s, brilho, (mx + 2, my + 2, 18, 12))
            for linha in range(3):
                largura = 4 + int((t * 5 + linha * 3 + mesa.x) % 10)
                yl = my + 5 + linha * 3
                pygame.draw.line(s, (40, 120, 130), (mx + 4, yl), (mx + 4 + largura, yl))
        else:
            pygame.draw.rect(s, TELA_APAGADA, (mx + 2, my + 2, 18, 12))
        pygame.draw.rect(s, (24, 28, 38), (mx + 9, my + 18, 4, 3))
        pygame.draw.rect(s, (196, 202, 210) if ocupada else (150, 156, 166), (mesa.centerx - 8, mesa.y - 1, 22, 4))
        pygame.draw.rect(s, (226, 230, 236), (mesa.right - 12, mesa.y - 5, 6, 6))           # caneca

    def _mesa_diretor(self, s: pygame.Surface, acesa: bool) -> None:
        m = MESA_DIRETOR
        pygame.draw.rect(s, MADEIRA_CLARA, (m.x, m.y, m.width, 14), border_radius=3)
        pygame.draw.rect(s, MADEIRA, (m.x, m.y + 14, m.width, m.height - 14))
        pygame.draw.rect(s, MADEIRA_ESCURA, (m.x, m.bottom - 3, m.width, 3))
        for dx in (8, 92):
            pygame.draw.rect(s, (24, 28, 38), (m.x + dx, m.y - 20, 26, 20), border_radius=2)
            pygame.draw.rect(s, TELA_ACESA if acesa else TELA_APAGADA, (m.x + dx + 2, m.y - 18, 22, 14))
        pygame.draw.rect(s, (226, 230, 236), (m.x + 40, m.y + 3, 14, 8))                   # papéis

    def _mesa_reuniao(self, s: pygame.Surface) -> None:
        pygame.draw.ellipse(s, (92, 73, 59), MESA_REUNIAO.inflate(6, 6))
        pygame.draw.ellipse(s, (111, 89, 68), MESA_REUNIAO)
        pygame.draw.ellipse(s, (130, 104, 80), MESA_REUNIAO.inflate(-30, -16))

    def _banco(self, s: pygame.Surface, x: int, y: int) -> None:
        pygame.draw.rect(s, CADEIRA, (x - 9, y - 8, 18, 10), border_radius=3)

    def _planta(self, s: pygame.Surface, x: int, y: int) -> None:
        pygame.draw.rect(s, (150, 92, 64), (x - 8, y - 6, 16, 12), border_radius=2)
        pygame.draw.rect(s, (118, 70, 50), (x - 8, y - 6, 16, 3))
        for dx, dy, r in ((0, -18, 9), (-7, -12, 7), (7, -12, 7), (0, -26, 6)):
            pygame.draw.circle(s, (54, 140, 84), (x + dx, y + dy), r)
        pygame.draw.circle(s, (76, 170, 104), (x - 3, y - 21), 4)

    # ------------------------------------------------------------------ agentes

    def _agente(self, s: pygame.Surface, ator: Ator, selected_id: str | None) -> None:
        x, y = ator.pos_desenho()
        pausa = pausa_sentado(ator, self._t_atual)
        anim = "alongando" if pausa == "alongar" else ator.animacao()
        fps = 8.0 if anim.startswith("andar") else (5.0 if anim in ("digitando", "falando") else 1.6)
        desvio = (sum(map(ord, ator.id)) % 7) * 0.13  # cada um respira num ritmo
        quadro = self.sprites.quadro(ator.id, anim, ator.t_anim + desvio, fps)
        indice = indice_quadro(anim, ator.t_anim + desvio, fps)
        rect = pygame.Rect(x - SPRITE_W // 2, y - SPRITE_H + 2, SPRITE_W, SPRITE_H)
        if not ator.sentado:  # sombra no chão
            sombra = pygame.Surface((26, 8), pygame.SRCALPHA)
            pygame.draw.ellipse(sombra, (0, 0, 0, 70), sombra.get_rect())
            s.blit(sombra, (x - 13, y - 4))
        if ator.id == selected_id and not ator.sentado:
            pygame.draw.ellipse(s, tema.COR["destaque"], (x - 20, y - 6, 40, 12), 2)
        if ator.id in self._destacados:
            self._halo(s, rect, self._t_atual)
        if ator.paused:
            quadro = quadro.copy()
            quadro.fill((150, 150, 150, 255), special_flags=pygame.BLEND_RGBA_MULT)
        s.blit(quadro, rect.topleft)
        if self._natal and ator.id in self._gorros_natal:  # por cima do agente, preso ao topo da cabeça
            gorro = self._gorro().superficie(anim, natal.balanco_pompom(self._t_atual, ator.id))
            s.blit(gorro, natal.posicao_gorro(rect, anim, indice, self.sprites.escala))
        if pausa == "cafe":
            moveis.caneca_com_vapor(s, x + 9, y - 26, self._t_atual)
        elif pausa == "telefone":
            moveis.telefone(s, x + 8, y - 42, self._t_atual)
        self.hitboxes.append((ator.id, rect.inflate(-8, -6)))

    def _halo(self, s: pygame.Surface, rect: pygame.Rect, t: float) -> None:
        """Brilho pulsante atrás do agente que está trabalhando na etapa atual."""
        pulso = 0.5 + 0.5 * math.sin(t * HALO_VELOCIDADE)
        halo = pygame.Surface((rect.width + 2 * HALO_MARGEM, rect.height + 2 * HALO_MARGEM), pygame.SRCALPHA)
        cor = (*tema.COR["natal_dourado"], int(HALO_ALFA_MIN + (HALO_ALFA_MAX - HALO_ALFA_MIN) * pulso))
        pygame.draw.ellipse(halo, cor, halo.get_rect(), 3)
        s.blit(halo, (rect.x - HALO_MARGEM, rect.y - HALO_MARGEM))

    def _rotulo(self, s: pygame.Surface, ator: Ator, dados: dict[str, Any], rect: pygame.Rect | None,
                selecionado: bool) -> None:
        if rect is None:
            return
        fn = tema.fonte(tema.TAM_PEQ, negrito=True)
        fr = tema.fonte(tema.TAM_PEQ)
        nome, _ = tema.texto_ajustado(fn, str(dados.get("name", ator.id)), rect.width - 10)
        cargo, _ = tema.texto_ajustado(fr, str(dados.get("role", "")), rect.width - 4)
        fundo = pygame.Surface(rect.size, pygame.SRCALPHA)
        fundo.fill((*tema.COR["fundo"], 170))
        s.blit(fundo, rect.topleft)
        if selecionado:
            pygame.draw.rect(s, tema.COR["destaque"], rect, 1)
        img_n = fn.render(nome, True, tema.COR["destaque"] if selecionado else tema.COR["texto"])
        img_c = fr.render(cargo, True, tema.COR["texto_2"])
        nx = rect.centerx - (img_n.get_width() + 8) // 2
        pygame.draw.circle(s, tema.COR[COR_STATUS.get(ator.status, "texto_2")], (nx + 3, rect.y + 7), 3)
        s.blit(img_n, (nx + 8, rect.y))
        s.blit(img_c, (rect.centerx - img_c.get_width() // 2, rect.y + 14))

    def _icone_estado(self, s: pygame.Surface, ator: Ator, t: float) -> None:
        x, y = ator.pos_desenho()
        topo = y - SPRITE_H - 2
        if ator.paused:
            self._pilula(s, x, topo, "pausado", tema.COR["texto_2"])
        elif ator.status == "ESPERANDO APROVAÇÃO":
            pulso = 0.6 + 0.4 * (0.5 + 0.5 * math.sin(t * 6))
            cor = tuple(int(c * pulso) for c in tema.COR["erro"])
            pygame.draw.circle(s, cor, (x, topo), 9)
            pygame.draw.circle(s, tema.COR["texto"], (x, topo), 9, 1)
            img = tema.fonte(tema.TAM_DADO, negrito=True).render("!", True, tema.COR["texto"])
            s.blit(img, (x - img.get_width() // 2, topo - img.get_height() // 2))
        elif ator.status == "AGUARDANDO IA":
            cor = tema.COR["alerta"]
            pygame.draw.polygon(s, cor, [(x - 6, topo - 8), (x + 6, topo - 8), (x, topo)])
            pygame.draw.polygon(s, cor, [(x - 6, topo + 8), (x + 6, topo + 8), (x, topo)], 1)
        elif ator.status == "ERRO":
            pygame.draw.circle(s, tema.COR["erro"], (x, topo), 8)
            img = tema.fonte(tema.TAM_PEQ, negrito=True).render("×", True, tema.COR["texto"])
            s.blit(img, (x - img.get_width() // 2, topo - img.get_height() // 2))

    def _pilula(self, s: pygame.Surface, x: int, y: int, texto: str, cor: tuple[int, int, int]) -> None:
        img = tema.fonte(tema.TAM_PEQ).render(texto, True, cor)
        rect = pygame.Rect(0, 0, img.get_width() + 10, img.get_height() + 2)
        rect.center = (x, y)
        pygame.draw.rect(s, tema.COR["elevada"], rect, border_radius=8)
        pygame.draw.rect(s, cor, rect, 1, border_radius=8)
        s.blit(img, (rect.x + 5, rect.y + 1))

    def _balao(self, s: pygame.Surface, ator: Ator, texto: str, tom: str = "normal") -> None:
        x, y = ator.pos_desenho()
        f = tema.fonte(tema.TAM_PEQ)
        linhas = tema.quebrar_linhas(f, texto, 190)[:3]
        largura = max(f.size(linha)[0] for linha in linhas) + 14
        altura = 15 * len(linhas) + 10
        rect = pygame.Rect(0, 0, largura, altura)
        rect.midbottom = (x, y - SPRITE_H - 10)
        rect.clamp_ip(pygame.Rect(4, CENA_RECORTE_Y + 4, self.width - 8, self.height - CENA_RECORTE_Y - 8))
        fundo, borda, espessura = BALAO_TOM.get(tom, BALAO_TOM["normal"])
        pygame.draw.rect(s, fundo, rect, border_radius=8)
        pygame.draw.rect(s, borda, rect, espessura, border_radius=8)
        bico_x = max(rect.x + 10, min(rect.right - 10, x))
        pygame.draw.polygon(s, fundo, [(bico_x - 5, rect.bottom - 1), (bico_x + 5, rect.bottom - 1),
                                       (bico_x, rect.bottom + 7)])
        for i, linha in enumerate(linhas):
            s.blit(f.render(linha, True, (28, 34, 46)), (rect.x + 7, rect.y + 5 + i * 15))

    def _dica(self, s: pygame.Surface, texto: str, pos: tuple[int, int]) -> None:
        img = tema.fonte(tema.TAM_PEQ + 1).render(texto, True, tema.COR["texto"])
        rect = pygame.Rect(pos[0] + 14, pos[1] - 6, img.get_width() + 12, img.get_height() + 6)
        rect.clamp_ip(pygame.Rect(0, CENA_RECORTE_Y, self.width, self.height - CENA_RECORTE_Y))
        pygame.draw.rect(s, tema.COR["elevada"], rect, border_radius=6)
        pygame.draw.rect(s, tema.COR["destaque"], rect, 1, border_radius=6)
        s.blit(img, (rect.x + 6, rect.y + 3))


# ====================================================================== cartão do agente

CARTAO = pygame.Rect(150, 70, 520, 380)
PERFIL_TEXTO = {"acelerado": "acelerado", "detalhista": "detalhista", "cetico": "cético", "criativo": "criativo",
                "calmo": "calmo"}


def _ha_quanto(iso: str | None) -> str:
    if not iso:
        return "—"
    try:
        quando = datetime.fromisoformat(iso)
    except ValueError:
        return "—"
    if quando.tzinfo is None:
        quando = quando.replace(tzinfo=timezone.utc)
    seg = int((datetime.now(timezone.utc) - quando).total_seconds())
    if seg < 60:
        return "agora há pouco"
    if seg < 3600:
        return f"há {seg // 60} min"
    if seg < 86400:
        return f"há {seg // 3600} h"
    return f"há {seg // 86400} dia(s)"


def ia_do_agente(agent: dict[str, Any], snapshot: dict[str, Any]) -> str:
    """Qual IA o agente usou. Hoje só o Diretor conversa com IA; os outros usam regras e coletores."""
    if agent.get("id") == "diretor":
        ia = snapshot.get("ia") or {}
        if ia.get("ultimo"):
            nomes = {"groq": "Groq", "cloudflare": "Cloudflare", "claude_code": "Claude Code", "ollama": "Ollama"}
            return f"{nomes.get(ia['ultimo'], ia['ultimo'])} · {ia.get('ultimo_modelo') or ''}".strip(" ·")
        return "nenhuma resposta ainda"
    return "não usa IA (regras e coletores)"


def draw_agent_detail(surface: pygame.Surface, agent: dict[str, Any] | None, logs: list[dict[str, str]],
                      *, snapshot: dict[str, Any] | None = None, historico: bool = False) -> None:
    """Cartão do agente selecionado (os botões do pygame_gui ficam no rodapé do cartão)."""
    if agent is None:
        return
    snapshot = snapshot or {}
    r = CARTAO
    sombra = pygame.Surface((r.width + 8, r.height + 8), pygame.SRCALPHA)
    sombra.fill((0, 0, 0, 90))
    surface.blit(sombra, (r.x - 2, r.y + 4))
    tema.caixa(surface, r, fundo="elevada", borda="destaque")
    x0 = r.x + tema.PAD
    largura = r.width - 2 * tema.PAD
    status = str(agent.get("status", "PARADO"))
    tema.texto(surface, None, str(agent.get("name", "")), (x0, r.y + 14), cor="texto", tam=tema.TAM_TIT, negrito=True)
    tema.texto(surface, None, str(agent.get("role", "")), (x0, r.y + 44), cor="texto_2", tam=tema.TAM_DADO)
    cor = COR_STATUS.get(status, "texto_2")
    estado = "pausado" if agent.get("paused") else STATUS_TEXTO.get(status, status.lower())
    tema.ponto(surface, (r.right - tema.PAD - 140, r.y + 28), cor, 5)
    tema.texto(surface, None, estado, (r.right - tema.PAD - 130, r.y + 19), cor=cor, negrito=True, largura_max=130)
    tema.separador(surface, x0, r.right - tema.PAD, r.y + 70)

    if historico:
        tema.texto(surface, None, "HISTÓRICO", (x0, r.y + 82), cor="texto_2", tam=tema.TAM_PEQ, negrito=True)
        if not logs:
            tema.texto(surface, None, "Ainda não há ações registradas.", (x0, r.y + 104), cor="texto_2")
        for i, item in enumerate(logs[-10:]):
            cor_log = "erro" if item.get("level") == "ERROR" else "texto"
            tema.texto(surface, None, _ha_quanto(item.get("created_at")), (r.right - tema.PAD, r.y + 104 + i * 21),
                       cor="texto_2", tam=tema.TAM_PEQ, alinhar="dir")
            tema.texto(surface, None, str(item.get("message", "")), (x0, r.y + 102 + i * 21), cor=cor_log,
                       largura_max=largura - 110)
        return

    def linha(y: int, rotulo: str, valor: str) -> None:
        tema.texto(surface, None, rotulo.upper(), (x0, y), cor="texto_2", tam=tema.TAM_PEQ, negrito=True)
        for i, parte in enumerate(wrap_lines(valor, largura, 13)[:2]):
            tema.texto(surface, None, parte, (x0, y + 18 + i * 18), cor="texto", largura_max=largura)

    linha(r.y + 84, "Tarefa atual", str(agent.get("current_task") or "Sem tarefa no momento"))
    ultimo = logs[-1] if logs else None
    entrega = (f"{ultimo['message']} · {_ha_quanto(ultimo.get('created_at'))}" if ultimo
               else "Nenhuma entrega registrada")
    linha(r.y + 154, "Última entrega", entrega)
    linha(r.y + 224, "IA usada na última tarefa", ia_do_agente(agent, snapshot))
    humor = ((snapshot.get("rh") or {}).get("humor") or {}).get(str(agent.get("id")))
    if humor:
        y = r.y + 280
        meia = (largura - 3 * tema.G) // 2
        for i, (rotulo, valor, cor) in enumerate((
                ("Estresse", humor.get("estresse", 0),
                 "erro" if humor.get("estresse", 0) >= 75 else "alerta" if humor.get("estresse", 0) >= 50 else "sucesso"),
                ("Satisfação", humor.get("satisfacao", 0),
                 "sucesso" if humor.get("satisfacao", 0) >= 60 else "alerta" if humor.get("satisfacao", 0) >= 35 else "erro"))):
            x = x0 + i * (meia + 3 * tema.G)
            tema.texto(surface, None, f"{rotulo.upper()} {int(valor)}", (x, y), cor="texto_2", tam=tema.TAM_PEQ,
                       negrito=True)
            tema.barra(surface, pygame.Rect(x, y + 18, meia, 6), float(valor), 100, cor=cor)
        perfil = PERFIL_TEXTO.get(str(humor.get("perfil")), str(humor.get("perfil", "")))
        extra = f"Perfil {perfil}"
        if humor.get("origem"):
            extra += f" · contratado do agency-agents ({humor['origem'].split('/')[-1]})"
        tema.texto(surface, None, extra, (x0, y + 30), cor="texto_2", tam=tema.TAM_PEQ, largura_max=largura)
