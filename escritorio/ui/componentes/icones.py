"""Ícones simples e originais desenhados por código (linhas e formas).

Cada ícone é desenhado dentro de um quadrado ``rect`` com a cor pedida;
nenhum asset externo.
"""

from __future__ import annotations

import math
from collections.abc import Callable

import pygame

from .. import tokens

Desenho = Callable[[pygame.Surface, pygame.Rect, tokens.Cor, int], None]


def _p(r: pygame.Rect, fx: float, fy: float) -> tuple[int, int]:
    return (int(r.x + r.width * fx), int(r.y + r.height * fy))


def _escritorio(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    pygame.draw.lines(s, c, False, [_p(r, .1, .5), _p(r, .5, .12), _p(r, .9, .5)], w)
    pygame.draw.rect(s, c, pygame.Rect(_p(r, .22, .45), (int(r.width * .56), int(r.height * .45))), w)


def _ofertas(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    pygame.draw.circle(s, c, _p(r, .42, .42), int(r.width * .3), w)
    pygame.draw.line(s, c, _p(r, .64, .64), _p(r, .92, .92), w + 1)


def _relatorios(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    pygame.draw.rect(s, c, pygame.Rect(_p(r, .2, .08), (int(r.width * .6), int(r.height * .84))), w, 2)
    for fy in (.32, .5, .68):
        pygame.draw.line(s, c, _p(r, .32, fy), _p(r, .68, fy), w)


def _agentes(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    pygame.draw.circle(s, c, _p(r, .36, .32), int(r.width * .15), w)
    pygame.draw.arc(s, c, pygame.Rect(_p(r, .1, .55), (int(r.width * .52), int(r.height * .6))), 0, math.pi, w)
    pygame.draw.circle(s, c, _p(r, .7, .38), int(r.width * .12), w)
    pygame.draw.arc(s, c, pygame.Rect(_p(r, .52, .6), (int(r.width * .4), int(r.height * .5))), 0, math.pi, w)


def _configuracoes(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    centro = r.center
    raio = r.width * .34
    for i in range(8):
        ang = i * math.pi / 4
        a = (centro[0] + math.cos(ang) * raio * .7, centro[1] + math.sin(ang) * raio * .7)
        b = (centro[0] + math.cos(ang) * raio * 1.25, centro[1] + math.sin(ang) * raio * 1.25)
        pygame.draw.line(s, c, a, b, w + 1)
    pygame.draw.circle(s, c, centro, int(raio), w)
    pygame.draw.circle(s, c, centro, max(1, int(raio * .35)), w)


def _radar(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    for f in (.42, .26, .1):
        pygame.draw.circle(s, c, r.center, max(1, int(r.width * f)), w)
    pygame.draw.line(s, c, r.center, _p(r, .82, .2), w)


def _play(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    pygame.draw.polygon(s, c, [_p(r, .28, .15), _p(r, .82, .5), _p(r, .28, .85)])


def _pausa(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    for fx in (.28, .58):
        pygame.draw.rect(s, c, pygame.Rect(_p(r, fx, .18), (int(r.width * .16), int(r.height * .64))))


def _fechar(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    pygame.draw.line(s, c, _p(r, .22, .22), _p(r, .78, .78), w + 1)
    pygame.draw.line(s, c, _p(r, .78, .22), _p(r, .22, .78), w + 1)


def _lixeira(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    pygame.draw.line(s, c, _p(r, .15, .22), _p(r, .85, .22), w)
    pygame.draw.lines(s, c, False, [_p(r, .25, .25), _p(r, .3, .88), _p(r, .7, .88), _p(r, .75, .25)], w)
    pygame.draw.line(s, c, _p(r, .4, .1), _p(r, .6, .1), w)


def _pasta(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    pygame.draw.lines(s, c, True, [_p(r, .1, .25), _p(r, .4, .25), _p(r, .5, .35), _p(r, .9, .35),
                                   _p(r, .9, .82), _p(r, .1, .82)], w)


def _copiar(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    pygame.draw.rect(s, c, pygame.Rect(_p(r, .14, .14), (int(r.width * .5), int(r.height * .55))), w, 2)
    pygame.draw.rect(s, c, pygame.Rect(_p(r, .36, .32), (int(r.width * .5), int(r.height * .55))), w, 2)


def _colar(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    pygame.draw.rect(s, c, pygame.Rect(_p(r, .2, .16), (int(r.width * .6), int(r.height * .74))), w, 2)
    pygame.draw.rect(s, c, pygame.Rect(_p(r, .36, .08), (int(r.width * .28), int(r.height * .16))))


def _mais(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    pygame.draw.line(s, c, _p(r, .5, .18), _p(r, .5, .82), w + 1)
    pygame.draw.line(s, c, _p(r, .18, .5), _p(r, .82, .5), w + 1)


def _floco(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    raio = r.width * .42
    for i in range(3):
        ang = i * math.pi / 3
        dx, dy = math.cos(ang) * raio, math.sin(ang) * raio
        pygame.draw.line(s, c, (r.centerx - dx, r.centery - dy), (r.centerx + dx, r.centery + dy), w)
    pygame.draw.circle(s, c, r.center, max(1, int(r.width * .1)))


def _chat(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    pygame.draw.rect(s, c, pygame.Rect(_p(r, .1, .15), (int(r.width * .8), int(r.height * .55))), w, 3)
    pygame.draw.polygon(s, c, [_p(r, .3, .68), _p(r, .3, .9), _p(r, .5, .68)])


def _atualizar(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    caixa = r.inflate(-r.width // 4, -r.height // 4)
    pygame.draw.arc(s, c, caixa, .4, 2 * math.pi - .4, w + 1)
    pygame.draw.polygon(s, c, [_p(r, .8, .3), _p(r, .95, .52), _p(r, .66, .52)])


def _link(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    pygame.draw.rect(s, c, pygame.Rect(_p(r, .15, .2), (int(r.width * .6), int(r.height * .65))), w, 2)
    pygame.draw.line(s, c, _p(r, .45, .55), _p(r, .9, .1), w + 1)
    pygame.draw.lines(s, c, False, [_p(r, .62, .1), _p(r, .9, .1), _p(r, .9, .38)], w + 1)


def _exportar(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    pygame.draw.line(s, c, _p(r, .5, .1), _p(r, .5, .62), w + 1)
    pygame.draw.lines(s, c, False, [_p(r, .3, .32), _p(r, .5, .1), _p(r, .7, .32)], w + 1)
    pygame.draw.lines(s, c, False, [_p(r, .15, .6), _p(r, .15, .88), _p(r, .85, .88), _p(r, .85, .6)], w)


def _check(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    pygame.draw.lines(s, c, False, [_p(r, .18, .52), _p(r, .42, .76), _p(r, .84, .26)], w + 1)


def _alerta(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    pygame.draw.polygon(s, c, [_p(r, .5, .1), _p(r, .92, .86), _p(r, .08, .86)], w)
    pygame.draw.line(s, c, _p(r, .5, .38), _p(r, .5, .62), w + 1)
    pygame.draw.circle(s, c, _p(r, .5, .74), max(1, w))


def _olho(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    pygame.draw.ellipse(s, c, pygame.Rect(_p(r, .08, .26), (int(r.width * .84), int(r.height * .48))), w)
    pygame.draw.circle(s, c, r.center, max(2, int(r.width * .13)))


def _zoom_mais(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    _ofertas(s, r, c, w)
    pygame.draw.line(s, c, _p(r, .3, .42), _p(r, .54, .42), w)
    pygame.draw.line(s, c, _p(r, .42, .3), _p(r, .42, .54), w)


def _zoom_menos(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    _ofertas(s, r, c, w)
    pygame.draw.line(s, c, _p(r, .3, .42), _p(r, .54, .42), w)


def _centralizar(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    pygame.draw.circle(s, c, r.center, int(r.width * .3), w)
    for a, b in ((_p(r, .5, .05), _p(r, .5, .25)), (_p(r, .5, .75), _p(r, .5, .95)),
                 (_p(r, .05, .5), _p(r, .25, .5)), (_p(r, .75, .5), _p(r, .95, .5))):
        pygame.draw.line(s, c, a, b, w)


def _seta_cima(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    pygame.draw.lines(s, c, False, [_p(r, .2, .65), _p(r, .5, .35), _p(r, .8, .65)], w + 1)


def _seta_baixo(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    pygame.draw.lines(s, c, False, [_p(r, .2, .35), _p(r, .5, .65), _p(r, .8, .35)], w + 1)


def _upload(s: pygame.Surface, r: pygame.Rect, c: tokens.Cor, w: int) -> None:
    _exportar(s, r, c, w)


ICONES: dict[str, Desenho] = {
    "escritorio": _escritorio,
    "ofertas": _ofertas,
    "busca": _ofertas,
    "relatorios": _relatorios,
    "agentes": _agentes,
    "configuracoes": _configuracoes,
    "radar": _radar,
    "play": _play,
    "pausa": _pausa,
    "fechar": _fechar,
    "lixeira": _lixeira,
    "pasta": _pasta,
    "copiar": _copiar,
    "colar": _colar,
    "mais": _mais,
    "floco": _floco,
    "chat": _chat,
    "atualizar": _atualizar,
    "link": _link,
    "exportar": _exportar,
    "importar": _upload,
    "check": _check,
    "alerta": _alerta,
    "olho": _olho,
    "zoom_mais": _zoom_mais,
    "zoom_menos": _zoom_menos,
    "centralizar": _centralizar,
    "seta_cima": _seta_cima,
    "seta_baixo": _seta_baixo,
}


def icone(sup: pygame.Surface, nome: str, rect: pygame.Rect, cor: tokens.Cor, espessura: int = 2) -> None:
    desenho = ICONES.get(nome)
    if desenho is None:
        raise KeyError(f"Ícone desconhecido: {nome}")
    desenho(sup, rect, cor, espessura)
