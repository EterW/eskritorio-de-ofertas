"""Modo Natal: decoração do escritório em pixel art original, desenhada por código e pré-renderizada.

- Árvore com pisca-pisca (4 fases de cor) e presentes embaixo, no canto livre da sala de reunião: área que
  nenhum caminho entre mesas, porta, copa, bebedouro, sofá, salas, lugares da reunião e fila do Diretor
  atravessa.
- Faixa da parede (guirlanda, luzinhas em volta das janelas e meias): uma superfície por fase, cacheada.
- Neve do lado de fora das janelas: no máximo ``MAX_NEVE`` partículas, criadas uma vez e reaproveitadas.
- Enfeite, caneca ou presente pequeno em cada mesa.
- Gorro de Papai Noel ancorado no topo da cabeça de cada quadro, com pompom balançando.

Nada daqui é desenhado com o modo desligado: a cena só chama este módulo quando ``natal`` é verdadeiro.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

import pygame

from . import tokens
from .planta import (
    JANELA_DX,
    JANELA_H,
    JANELA_W,
    JANELA_Y,
    LARGURA_CENA,
    PAINEL_METAS_X,
    PAINEL_RELOGIO_X,
    PAREDE_PASSO,
    PAREDE_X0,
    SALA_DIRETOR,
    SALA_REUNIAO,
)
from .sprites import gerador

VERMELHO = tokens.COR["natal_vermelho"]
VERDE = tokens.COR["natal_verde"]
DOURADO = tokens.COR["natal_dourado"]
BRANCO = tokens.PALETA_CENA["paper"]
NEVE = tokens.PALETA_CENA["white"]
CONTORNO = gerador.ESCURO
VERDE_ESCURO = tokens.misturar(VERDE, CONTORNO, 0.45)
VERMELHO_ESCURO = tokens.misturar(VERMELHO, CONTORNO, 0.4)
APAGADA = 0.55  # quanto a luzinha "apagada" escurece no ciclo
CORES_LUZ = (VERMELHO, VERDE, DOURADO)
SALAS = (SALA_REUNIAO, SALA_DIRETOR)
FASES = 4
VEL_PISCA = 1.6          # fases por segundo (ciclo suave)
MAX_NEVE = 150
NEVE_VEL = (9.0, 22.0)   # px/s
NEVE_DERIVA = 3.0
DT_MAX = 0.1
SEMENTE = 2512

# --- chão: árvore e presentes (pegadas validadas por teste: tiles livres, fora dos caminhos)
PEGADA_ARVORE = pygame.Rect(640, 204, 18, 12)
PEGADAS_PRESENTES = (pygame.Rect(634, 212, 8, 7), pygame.Rect(656, 212, 8, 7), pygame.Rect(645, 214, 9, 6))
ARVORE_W, ARVORE_H = 52, 74
CAMADAS_ARVORE = ((40, 16), (32, 15), (24, 14), (14, 12))  # (largura, altura) de baixo para cima

# --- gorro: grade do sprite (x 0..15), linhas relativas ao topo da cabeça (r = 0 é 4 linhas acima)
GORRO_DX, GORRO_DY = -1, -4  # deslocamento da superfície do gorro em px da grade (antes da escala)
_GORRO_COLS, _GORRO_LINHAS = 20, 9  # cobre a grade x -2..17, linhas -1..7 (contorno incluso)
GORRO_FAIXA = ((5, 3, 12), (6, 3, 12))
GORRO_CORPO = ((4, 4, 11), (3, 5, 11), (2, 7, 12), (1, 10, 13))
GORRO_POMPOM = ((0, 13, 14), (1, 13, 14))
POMPOM_VEL = 2.4


def janelas(largura: int = LARGURA_CENA) -> list[pygame.Rect]:
    """Moldura de cada janela da parede do fundo (mesma regra da cena)."""
    return [pygame.Rect(x + JANELA_DX, JANELA_Y, JANELA_W, JANELA_H)
            for x in range(PAREDE_X0, largura - PAREDE_X0, PAREDE_PASSO) if x not in (PAINEL_METAS_X, PAINEL_RELOGIO_X)]


def vidros_das_janelas(largura: int = LARGURA_CENA) -> list[pygame.Rect]:
    """Área do vidro (onde a neve cai)."""
    return [j.inflate(-4, -4) for j in janelas(largura)]


def pegadas_no_chao() -> list[pygame.Rect]:
    return [PEGADA_ARVORE.copy(), *(p.copy() for p in PEGADAS_PRESENTES)]


def fase(t: float) -> int:
    return int(t * VEL_PISCA) % FASES


@dataclass(slots=True)
class Floco:
    x: float
    y: float
    vel: float
    janela: int
    tam: int


def _luz(cor: tokens.Cor, acesa: bool) -> tokens.Cor:
    return cor if acesa else tokens.misturar(cor, CONTORNO, APAGADA)


def _presente(largura: int, altura: int, caixa: tokens.Cor, fita: tokens.Cor) -> pygame.Surface:
    sup = pygame.Surface((largura, altura + 2), pygame.SRCALPHA)
    pygame.draw.rect(sup, caixa, (0, 2, largura, altura))
    pygame.draw.rect(sup, CONTORNO, (0, 2, largura, altura), 1)
    pygame.draw.line(sup, fita, (largura // 2, 2), (largura // 2, altura + 1))
    pygame.draw.line(sup, fita, (1, 2 + altura // 2), (largura - 2, 2 + altura // 2))
    pygame.draw.line(sup, fita, (largura // 2 - 2, 0), (largura // 2 + 2, 0))
    return sup


class DecoracaoNatal:
    """Tudo do Natal que não é gorro. Superfícies pré-renderizadas; só a neve muda a cada quadro."""

    def __init__(self, largura: int = LARGURA_CENA) -> None:
        self.janelas = janelas(largura)
        self.vidros = vidros_das_janelas(largura)
        self._sorteio = random.Random(SEMENTE)
        por_janela = MAX_NEVE // max(1, len(self.vidros))
        self.neve: list[Floco] = [self._novo_floco(i, inicio=True) for i in range(len(self.vidros))
                                  for _ in range(por_janela)]
        self._t_anterior: float | None = None
        self._faixas = [self._faixa(f, largura) for f in range(FASES)]
        self._arvores = [self._arvore(f) for f in range(FASES)]
        self._itens_mesa = (self._caneca(), self._enfeite(), _presente(9, 7, VERDE, DOURADO))

    # ------------------------------------------------------------ neve

    def _novo_floco(self, janela: int, *, inicio: bool) -> Floco:
        v = self.vidros[janela]
        y = self._sorteio.uniform(v.top, v.bottom - 1) if inicio else float(v.top)
        return Floco(self._sorteio.uniform(v.left, v.right - 2), y, self._sorteio.uniform(*NEVE_VEL), janela,
                     self._sorteio.choice((1, 1, 2)))

    def _reciclar(self, floco: Floco) -> None:
        v = self.vidros[floco.janela]
        floco.y = float(v.top)
        floco.x = self._sorteio.uniform(v.left, v.right - 2)
        floco.vel = self._sorteio.uniform(*NEVE_VEL)

    def _nevar(self, sup: pygame.Surface, t: float) -> None:
        dt = 0.0 if self._t_anterior is None else max(0.0, min(DT_MAX, t - self._t_anterior))
        self._t_anterior = t
        for floco in self.neve:
            v = self.vidros[floco.janela]
            floco.y += floco.vel * dt
            floco.x += math.sin(t * 1.3 + floco.vel) * NEVE_DERIVA * dt
            if floco.y >= v.bottom - floco.tam or not v.left <= floco.x < v.right - floco.tam:
                self._reciclar(floco)
            sup.fill(NEVE, (int(floco.x), int(floco.y), floco.tam, floco.tam))

    # ------------------------------------------------------------ faixa da parede

    def _faixa(self, f: int, largura: int) -> pygame.Surface:
        sup = pygame.Surface((largura, JANELA_Y + JANELA_H + 40), pygame.SRCALPHA)
        # guirlanda ao longo do alto da parede, em festões
        for x in range(PAREDE_X0, largura - PAREDE_X0, PAREDE_PASSO):
            pygame.draw.arc(sup, VERDE_ESCURO, (x, 22, PAREDE_PASSO, 22), math.pi, 2 * math.pi, 5)
            pygame.draw.arc(sup, VERDE, (x, 21, PAREDE_PASSO, 21), math.pi, 2 * math.pi, 3)
            meio = x + PAREDE_PASSO // 2
            pygame.draw.circle(sup, VERMELHO if (x // PAREDE_PASSO) % 2 else DOURADO, (meio, 42), 3)
            pygame.draw.circle(sup, CONTORNO, (meio, 42), 3, 1)
        # luzinhas em volta das janelas, alternando cor e brilho
        for j in self.janelas:
            pontos = [(px, j.top - 3) for px in range(j.left, j.right + 1, 6)]
            pontos += [(j.right + 3, py) for py in range(j.top + 4, j.bottom, 6)]
            pontos += [(px, j.bottom + 3) for px in range(j.right, j.left - 1, -6)]
            pontos += [(j.left - 3, py) for py in range(j.bottom - 4, j.top, -6)]
            for i, (px, py) in enumerate(pontos):
                cor = CORES_LUZ[(i + f) % len(CORES_LUZ)]
                sup.fill(_luz(cor, (i + f) % 2 == 0), (px - 1, py - 1, 2, 2))
        # meias penduradas embaixo de uma janela a cada três (nunca sobre as paredes das salas)
        for k, j in enumerate(self.janelas):
            if k % 3 == 1 and not any(sala.left <= j.right and j.left <= sala.right for sala in SALAS):
                for dx in (8, 30):
                    self._meia(sup, j.left + dx, j.bottom + 8, VERMELHO if dx == 8 else VERDE)
        return sup

    @staticmethod
    def _meia(sup: pygame.Surface, x: int, y: int, cor: tokens.Cor) -> None:
        pygame.draw.line(sup, CONTORNO, (x + 3, y - 4), (x + 3, y))
        pygame.draw.rect(sup, cor, (x + 1, y + 3, 5, 8))
        pygame.draw.rect(sup, cor, (x + 1, y + 8, 9, 4))
        pygame.draw.rect(sup, BRANCO, (x, y, 7, 3))
        pygame.draw.rect(sup, CONTORNO, (x, y, 7, 12), 1)

    # ------------------------------------------------------------ árvore e mesas

    def _arvore(self, f: int) -> pygame.Surface:
        sup = pygame.Surface((ARVORE_W, ARVORE_H), pygame.SRCALPHA)
        cx, base = ARVORE_W // 2, ARVORE_H - 12
        pygame.draw.rect(sup, tokens.misturar(VERMELHO, CONTORNO, 0.5), (cx - 6, base, 12, 9))  # vaso
        pygame.draw.rect(sup, CONTORNO, (cx - 6, base, 12, 9), 1)
        y = base
        luz = 0
        for largura, altura in CAMADAS_ARVORE:
            topo = y - altura
            pontos = [(cx - largura // 2, y), (cx + largura // 2, y), (cx, topo - altura // 3)]
            pygame.draw.polygon(sup, VERDE, pontos)
            pygame.draw.polygon(sup, VERDE_ESCURO, [(cx, topo - altura // 3), (cx + largura // 2, y), (cx, y)])
            pygame.draw.polygon(sup, CONTORNO, pontos, 1)
            for k in range(1, 4):
                px = cx - largura // 2 + k * largura // 4
                sup.fill(_luz(CORES_LUZ[(luz + f) % 3], (luz + f) % 2 == 0), (px - 1, y - 4 - (k % 2) * 3, 2, 2))
                luz += 1
            y = topo + altura // 4
        estrela = [(cx, y - 13), (cx + 3, y - 7), (cx + 7, y - 7), (cx + 4, y - 3), (cx + 5, y + 2), (cx, y - 1),
                   (cx - 5, y + 2), (cx - 4, y - 3), (cx - 7, y - 7), (cx - 3, y - 7)]
        pygame.draw.polygon(sup, DOURADO if f % 2 == 0 else tokens.misturar(DOURADO, BRANCO, 0.4), estrela)
        pygame.draw.polygon(sup, CONTORNO, estrela, 1)
        return sup

    @staticmethod
    def _caneca() -> pygame.Surface:
        sup = pygame.Surface((10, 9), pygame.SRCALPHA)
        pygame.draw.rect(sup, VERMELHO, (0, 1, 7, 8))
        pygame.draw.rect(sup, BRANCO, (0, 4, 7, 2))
        pygame.draw.rect(sup, CONTORNO, (0, 1, 7, 8), 1)
        pygame.draw.rect(sup, VERMELHO, (6, 3, 3, 4), 1)
        return sup

    @staticmethod
    def _enfeite() -> pygame.Surface:
        sup = pygame.Surface((9, 10), pygame.SRCALPHA)
        pygame.draw.circle(sup, DOURADO, (4, 6), 4)
        pygame.draw.circle(sup, CONTORNO, (4, 6), 4, 1)
        sup.fill(BRANCO, (3, 4, 1, 1))
        sup.fill(VERMELHO, (3, 0, 3, 2))
        return sup

    def desenhar_fundo(self, sup: pygame.Surface, t: float) -> None:
        """Neve nos vidros e a faixa da parede (logo depois do fundo estático)."""
        self._nevar(sup, t)
        sup.blit(self._faixas[fase(t)], (0, 0))

    def desenhar_arvore(self, sup: pygame.Surface, t: float) -> None:
        arvore = self._arvores[fase(t)]
        sup.blit(arvore, (PEGADA_ARVORE.centerx - ARVORE_W // 2, PEGADA_ARVORE.bottom - ARVORE_H + 3))
        for pegada, (caixa, fita) in zip(PEGADAS_PRESENTES, ((VERMELHO, DOURADO), (VERDE, VERMELHO),
                                                              (DOURADO, VERMELHO)), strict=True):
            sup.blit(_presente_cache(pegada.width, pegada.height, caixa, fita), (pegada.x, pegada.y - 2))

    def desenhar_mesa(self, sup: pygame.Surface, mesa: pygame.Rect, indice: int) -> None:
        item = self._itens_mesa[indice % len(self._itens_mesa)]
        sup.blit(item, (mesa.x + 3, mesa.y - item.get_height() + 4))


_PRESENTES: dict[tuple[int, int, tokens.Cor, tokens.Cor], pygame.Surface] = {}


def _presente_cache(largura: int, altura: int, caixa: tokens.Cor, fita: tokens.Cor) -> pygame.Surface:
    chave = (largura, altura, caixa, fita)
    if chave not in _PRESENTES:
        _PRESENTES[chave] = _presente(largura, altura, caixa, fita)
    return _PRESENTES[chave]


# ===================================================================== gorro

def _espelhado(anim: str) -> bool:
    """Ponta do gorro cai para trás: espelha quando o agente anda para a direita ou de costas."""
    return anim in ("andar_dir", "andar_cima")


class Gorros:
    """Gorro pré-renderizado na escala dos sprites: 2 orientações × 3 posições do pompom."""

    def __init__(self, escala: int = gerador.ESCALA) -> None:
        self.escala = escala
        self._cache: dict[tuple[bool, int], pygame.Surface] = {}

    def superficie(self, anim: str, balanco: int) -> pygame.Surface:
        chave = (_espelhado(anim), max(-1, min(1, balanco)))
        if chave not in self._cache:
            self._cache[chave] = self._desenhar(*chave)
        return self._cache[chave]

    def _desenhar(self, espelhado: bool, balanco: int) -> pygame.Surface:
        px: dict[tuple[int, int], tokens.Cor] = {}

        def pinta(faixas: tuple[tuple[int, int, int], ...], cor: tokens.Cor, dx: int = 0) -> None:
            for linha, x0, x1 in faixas:
                for x in range(x0 + dx, x1 + dx + 1):
                    gx = (gerador.W - 1 - x) if espelhado else x
                    px[(gx + 2, linha + 1)] = cor  # +2/+1: margem do contorno (grade x -2.., linha -1..)

        pinta(GORRO_CORPO, VERMELHO)
        pinta(((4, 4, 5),), VERMELHO_ESCURO)
        pinta(GORRO_FAIXA, BRANCO)
        pinta(GORRO_POMPOM, BRANCO, dx=balanco)
        sup = pygame.Surface((_GORRO_COLS, _GORRO_LINHAS), pygame.SRCALPHA)
        for (x, y), cor in px.items():
            sup.set_at((x, y), cor)
        for x in range(_GORRO_COLS):
            for y in range(_GORRO_LINHAS):
                if (x, y) not in px and any((x + dx, y + dy) in px for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))):
                    sup.set_at((x, y), CONTORNO)
        return pygame.transform.scale(sup, (_GORRO_COLS * self.escala, _GORRO_LINHAS * self.escala))


def posicao_gorro(rect_sprite: pygame.Rect, anim: str, quadro: int, escala: int = gerador.ESCALA) -> tuple[int, int]:
    """Canto superior esquerdo do gorro para o quadro ``quadro`` de ``anim`` desenhado em ``rect_sprite``."""
    return (rect_sprite.x + GORRO_DX * escala,
            rect_sprite.y + (gerador.topo_cabeca(anim, quadro) + GORRO_DY) * escala)


def balanco_pompom(t: float, agent_id: str) -> int:
    return round(math.sin(t * POMPOM_VEL + sum(map(ord, agent_id)) % 7))
