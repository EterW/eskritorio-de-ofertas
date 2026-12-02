"""Gerador de sprites pixel art dos funcionários (100% original, feito por código).

Cada personagem é desenhado pixel a pixel numa grade 16×24, ganha contorno
escuro de 1 px (fica 18×26) e é escalado por inteiro (sem suavização).

Folha de sprites (uma linha por animação, quadros de 18×26):
    0 idle_baixo   (2 quadros, respiração)
    1 andar_baixo  (4)
    2 andar_cima   (4)
    3 andar_esq    (4)
    4 andar_dir    (4)
    5 digitando    (2, sentado atrás da mesa, mãos no teclado)
    6 falando      (2, boca e gesto)
    7 alongando    (2, sentado, braços para cima: pausa)

Cada função tem um item na mão (prancheta, calculadora, gráfico, lupa) e a
roupa tem sombra lateral; tudo com as cores da paleta global (≤ 24).

PNGs gerados ficam em ``sprites/cache/``. Se existir ``sprites/custom/<id>.png``
com o mesmo layout, ele tem prioridade (o usuário pode desenhar os próprios).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import pygame

PASTA = Path(__file__).resolve().parent
PASTA_CACHE = PASTA / "cache"
PASTA_CUSTOM = PASTA / "custom"
VERSAO = 5  # muda quando o desenho muda (invalida o cache)

W, H = 16, 24            # grade do desenho
QW, QH = W + 2, H + 2    # quadro com contorno
ESCALA = 2

ANIMACOES: dict[str, tuple[int, int]] = {  # nome -> (linha, nº de quadros)
    "idle_baixo": (0, 2),
    "andar_baixo": (1, 4),
    "andar_cima": (2, 4),
    "andar_esq": (3, 4),
    "andar_dir": (4, 4),
    "digitando": (5, 2),
    "falando": (6, 2),
    "alongando": (7, 2),
}
COLUNAS = 4

# ===== Paleta global (24 cores no máximo) =====
Cor = tuple[int, int, int]
ESCURO: Cor = (22, 24, 33)        # contorno, olhos, sapatos, óculos, headset
BOCA: Cor = (150, 78, 78)
PAPEL: Cor = (232, 228, 214)
GRAVATA: Cor = (196, 52, 60)
CALCA: Cor = (46, 54, 78)
PELES: list[Cor] = [(241, 194, 150), (205, 145, 100), (141, 90, 60)]
CABELOS: list[Cor] = [(46, 34, 30), (120, 72, 40), (214, 170, 92), (150, 150, 160)]
# Equipe -> (camisa, sombra da camisa)
EQUIPES: dict[str, tuple[Cor, Cor]] = {
    "direcao": ((52, 76, 140), (36, 52, 100)),
    "prospeccao": ((38, 160, 150), (26, 112, 106)),
    "analise": ((128, 92, 196), (92, 64, 146)),
    "qualidade": ((230, 140, 60), (172, 98, 40)),
    "criacao": ((214, 92, 140), (160, 62, 102)),
    "operacao": ((92, 170, 84), (64, 124, 58)),
}


@dataclass(frozen=True, slots=True)
class Visual:
    equipe: str
    pele: int
    cabelo: int
    estilo: str            # "curto" | "longo" | "coque" | "careca"
    acessorio: str = ""    # na cabeça/corpo: "oculos" | "headset" | "gravata" | ""
    item: str = ""         # na mão: "prancheta" | "calculadora" | "grafico" | "lupa" | ""


VISUAIS: dict[str, Visual] = {
    "diretor": Visual("direcao", 1, 0, "curto", "gravata"),
    "minerador": Visual("prospeccao", 0, 1, "curto"),
    "tendencias": Visual("prospeccao", 2, 0, "longo"),
    "funil": Visual("analise", 0, 2, "coque"),
    "numeros": Visual("analise", 1, 3, "careca", "oculos", "calculadora"),
    "analista_metricas": Visual("analise", 2, 0, "curto", "oculos", "grafico"),
    "verificador": Visual("qualidade", 0, 0, "curto", item="prancheta"),
    "compliance": Visual("qualidade", 1, 2, "longo", item="prancheta"),
    "clonador": Visual("criacao", 2, 1, "coque"),
    "professor": Visual("criacao", 0, 3, "curto", "oculos"),
    "tesoureiro": Visual("operacao", 1, 0, "careca", item="calculadora"),
    "mensageiro": Visual("operacao", 0, 1, "curto", "headset"),
    "arquivista": Visual("operacao", 2, 2, "longo", "oculos"),
    "social": Visual("criacao", 1, 1, "longo", "headset"),
    "radar": Visual("prospeccao", 2, 3, "curto", "oculos", "lupa"),
}
VISUAL_PADRAO = Visual("operacao", 0, 0, "curto")


def paleta_usada() -> set[Cor]:
    cores: set[Cor] = {ESCURO, BOCA, PAPEL, GRAVATA, CALCA, *PELES, *CABELOS}
    for camisa, sombra in EQUIPES.values():
        cores.update((camisa, sombra))
    return cores


# ===== Desenho na grade =====

class _Grade:
    def __init__(self) -> None:
        self.px: list[list[Cor | None]] = [[None] * W for _ in range(H)]

    def ret(self, x: int, y: int, w: int, h: int, cor: Cor) -> None:
        for yy in range(max(0, y), min(H, y + h)):
            for xx in range(max(0, x), min(W, x + w)):
                self.px[yy][xx] = cor

    def p(self, x: int, y: int, cor: Cor) -> None:
        if 0 <= x < W and 0 <= y < H:
            self.px[y][x] = cor

    def espelhar(self) -> _Grade:
        g = _Grade()
        g.px = [list(reversed(linha)) for linha in self.px]
        return g


def _cores(v: Visual) -> dict[str, Cor]:
    camisa, sombra = EQUIPES.get(v.equipe, EQUIPES["operacao"])
    return {"pele": PELES[v.pele % len(PELES)], "cabelo": CABELOS[v.cabelo % len(CABELOS)],
            "camisa": camisa, "sombra": sombra}


def _cabeca_frente(g: _Grade, v: Visual, c: dict[str, Cor], dy: int, boca_aberta: bool) -> None:
    g.ret(4, 3 + dy, 8, 6, c["pele"])          # rosto
    g.ret(5, 9 + dy, 6, 1, c["pele"])          # queixo
    if v.estilo != "careca":
        g.ret(4, 1 + dy, 8, 2, c["cabelo"])
        g.ret(5, 0 + dy, 6, 1, c["cabelo"])
        g.ret(3, 2 + dy, 1, 3, c["cabelo"])
        g.ret(12, 2 + dy, 1, 3, c["cabelo"])
        g.ret(4, 3 + dy, 8, 1, c["cabelo"])    # franja
        if v.estilo == "longo":
            g.ret(3, 5 + dy, 1, 5, c["cabelo"])
            g.ret(12, 5 + dy, 1, 5, c["cabelo"])
        if v.estilo == "coque":
            g.ret(6, -1 + dy if dy else 0, 4, 1, c["cabelo"])
    else:
        g.ret(4, 2 + dy, 8, 1, c["pele"])
        g.p(3, 5 + dy, c["pele"])
        g.p(12, 5 + dy, c["pele"])
    g.ret(6, 5 + dy, 1, 2, ESCURO)             # olhos (2 px: leem melhor em escala 2x)
    g.ret(9, 5 + dy, 1, 2, ESCURO)
    if boca_aberta:
        g.ret(7, 7 + dy, 2, 2, BOCA)
    else:
        g.ret(7, 7 + dy, 2, 1, BOCA)
    if v.acessorio == "oculos":
        g.ret(5, 5 + dy, 2, 1, ESCURO)
        g.ret(8, 5 + dy, 3, 1, ESCURO)
        g.p(7, 5 + dy, ESCURO)
    if v.acessorio == "headset":
        g.ret(4, 0 + dy, 8, 1, ESCURO)
        g.ret(3, 4 + dy, 1, 3, ESCURO)
        g.ret(12, 4 + dy, 1, 3, ESCURO)
        g.p(11, 8 + dy, ESCURO)


def _cabeca_costas(g: _Grade, v: Visual, c: dict[str, Cor], dy: int) -> None:
    if v.estilo == "careca":
        g.ret(4, 2 + dy, 8, 7, c["pele"])
    else:
        g.ret(4, 1 + dy, 8, 8, c["cabelo"])
        g.ret(5, 0 + dy, 6, 1, c["cabelo"])
        if v.estilo == "longo":
            g.ret(4, 9 + dy, 8, 2, c["cabelo"])
        if v.estilo == "coque":
            g.ret(6, 0, 4, 2, c["cabelo"])
    g.ret(6, 9 + dy, 4, 1, c["pele"])          # nuca
    if v.acessorio == "headset":
        g.ret(4, 1 + dy, 8, 1, ESCURO)


def _tronco(g: _Grade, v: Visual, c: dict[str, Cor], dy: int, frente: bool) -> None:
    g.ret(3, 10 + dy, 10, 6, c["camisa"])
    g.ret(3, 11 + dy, 1, 4, c["sombra"])       # lado do corpo na sombra (luz vem da direita)
    g.ret(12, 14 + dy, 1, 1, c["sombra"])
    g.ret(3, 15 + dy, 10, 1, c["sombra"])
    if frente:
        g.ret(6, 10 + dy, 4, 1, c["pele"])     # gola
        if v.acessorio == "gravata":
            g.ret(7, 10 + dy, 2, 5, GRAVATA)


def _bracos(g: _Grade, c: dict[str, Cor], dy: int, balanco: int, gesto: bool = False) -> None:
    # balanco: -1, 0, 1 desloca as mãos (braço vai para frente e para trás)
    g.ret(1, 10 + dy, 2, 5 + balanco, c["sombra"])
    g.ret(1, 15 + dy + balanco, 2, 1, c["pele"])
    if gesto:
        g.ret(13, 8 + dy, 2, 3, c["sombra"])
        g.ret(13, 7 + dy, 2, 1, c["pele"])
    else:
        g.ret(13, 10 + dy, 2, 5 - balanco, c["sombra"])
        g.ret(13, 15 + dy - balanco, 2, 1, c["pele"])


def _item_frente(g: _Grade, v: Visual) -> None:
    """Item da função na mão direita (lado direito do sprite)."""
    if v.item == "prancheta":
        g.ret(12, 12, 3, 4, PAPEL)
        g.ret(13, 11, 1, 1, ESCURO)
        g.ret(12, 13, 2, 1, ESCURO)
    elif v.item == "calculadora":
        g.ret(12, 12, 3, 5, ESCURO)
        g.ret(12, 12, 3, 1, PAPEL)             # visor
        g.p(12, 14, PAPEL)
        g.p(14, 14, PAPEL)
        g.p(13, 16, PAPEL)
    elif v.item == "grafico":
        g.ret(11, 11, 4, 5, PAPEL)
        g.ret(11, 15, 1, 1, GRAVATA)           # barras subindo
        g.ret(12, 14, 1, 2, GRAVATA)
        g.ret(13, 13, 1, 3, GRAVATA)
        g.ret(14, 12, 1, 4, GRAVATA)
    elif v.item == "lupa":
        g.ret(11, 9, 4, 4, ESCURO)             # aro
        g.ret(12, 10, 2, 2, PAPEL)             # lente
        g.ret(13, 13, 1, 3, ESCURO)            # cabo até a mão


def _item_lado(g: _Grade, v: Visual, bx: int, dy: int) -> None:
    if v.item == "prancheta":
        g.ret(bx - 2, 13 + dy, 3, 4, PAPEL)
    elif v.item == "calculadora":
        g.ret(bx - 2, 13 + dy, 3, 4, ESCURO)
        g.ret(bx - 2, 13 + dy, 3, 1, PAPEL)
    elif v.item == "grafico":
        g.ret(bx - 2, 12 + dy, 3, 4, PAPEL)
        g.ret(bx - 1, 14 + dy, 1, 2, GRAVATA)
    elif v.item == "lupa":
        g.ret(bx - 2, 12 + dy, 3, 3, ESCURO)
        g.p(bx - 1, 13 + dy, PAPEL)


def _pernas_frente(g: _Grade, quadro: int) -> None:
    # quadro: 0 neutro, 1 esquerda levantada, 2 neutro, 3 direita levantada
    esq = 4 if quadro == 1 else 5
    dir_ = 4 if quadro == 3 else 5
    g.ret(4, 16, 3, esq, CALCA)
    g.ret(9, 16, 3, dir_, CALCA)
    g.ret(3, 16 + esq, 4, 2, ESCURO)
    g.ret(9, 16 + dir_, 4, 2, ESCURO)


def _corpo_lado(v: Visual, c: dict[str, Cor], quadro: int) -> _Grade:
    """Personagem virado para a ESQUERDA."""
    g = _Grade()
    dy = 1 if quadro in (1, 3) else 0
    # cabeça
    g.ret(4, 3 + dy, 7, 6, c["pele"])
    g.ret(5, 9 + dy, 5, 1, c["pele"])
    if v.estilo != "careca":
        g.ret(4, 1 + dy, 8, 2, c["cabelo"])
        g.ret(5, 0 + dy, 6, 1, c["cabelo"])
        g.ret(9, 3 + dy, 3, 4, c["cabelo"])
        if v.estilo == "longo":
            g.ret(9, 7 + dy, 3, 3, c["cabelo"])
        if v.estilo == "coque":
            g.ret(11, 1 + dy, 2, 2, c["cabelo"])
    g.p(3, 6 + dy, c["pele"])                   # nariz
    g.p(5, 5 + dy, ESCURO)                      # olho
    g.p(5, 8 + dy, BOCA)
    if v.acessorio == "oculos":
        g.ret(4, 5 + dy, 3, 1, ESCURO)
    if v.acessorio == "headset":
        g.ret(4, 0 + dy, 7, 1, ESCURO)
        g.ret(8, 4 + dy, 2, 3, ESCURO)
    # tronco
    g.ret(5, 10 + dy, 6, 6, c["camisa"])
    g.ret(10, 11 + dy, 1, 4, c["sombra"])
    g.ret(5, 15 + dy, 6, 1, c["sombra"])
    if v.acessorio == "gravata":
        g.ret(5, 10 + dy, 1, 4, GRAVATA)
    # pernas
    if quadro in (0, 2):
        g.ret(6, 16, 4, 6, CALCA)
        g.ret(5, 22, 5, 2, ESCURO)
    else:
        frente, tras = (4, 9) if quadro == 1 else (9, 4)
        g.ret(tras, 16, 3, 5, CALCA)
        g.ret(tras - (1 if tras == 4 else 0), 21, 4, 2, ESCURO)
        g.ret(frente, 16, 3, 6, CALCA)
        g.ret(frente - 1, 22, 4, 2, ESCURO)
    # braço (balança)
    bx = {0: 7, 1: 5, 2: 7, 3: 9}[quadro]
    g.ret(bx, 10 + dy, 2, 5, c["sombra"])
    g.ret(bx, 15 + dy, 2, 1, c["pele"])
    _item_lado(g, v, bx, dy)
    return g


def topo_cabeca(anim: str, quadro: int) -> int:
    """Linha da grade 16×24 onde começa a cabeça neste quadro (o mesmo ``dy`` usado em ``_desenhar``).

    É a âncora do gorro de Natal: acompanha a respiração, o passo e o alongamento.
    """
    if anim == "idle_baixo":
        return quadro % 2
    if anim == "alongando":
        return 1 - quadro % 2
    if anim.startswith("andar"):
        return 1 if quadro in (1, 3) else 0
    return 0


def _desenhar(v: Visual, anim: str, quadro: int) -> _Grade:
    c = _cores(v)
    g = _Grade()
    if anim in ("andar_esq", "andar_dir"):
        g = _corpo_lado(v, c, quadro)
        return g.espelhar() if anim == "andar_dir" else g

    if anim == "digitando":
        # Sentado atrás da mesa, de frente: a mesa cobre a cintura para baixo.
        _cabeca_frente(g, v, c, 0, False)
        _tronco(g, v, c, 0, frente=True)
        g.ret(1, 10, 2, 4, c["sombra"])
        g.ret(13, 10, 2, 4, c["sombra"])
        g.ret(2, 14, 3, 1, c["sombra"])
        g.ret(11, 14, 3, 1, c["sombra"])
        g.ret(4, 14 + (quadro % 2), 2, 1, c["pele"])      # mãos alternam no teclado
        g.ret(10, 15 - (quadro % 2), 2, 1, c["pele"])
        g.ret(4, 16, 8, 3, CALCA)
        return g

    if anim == "alongando":
        # Sentado, braços esticados para cima (pausa): o corpo sobe 1 px no segundo quadro.
        dy = -(quadro % 2)
        _cabeca_frente(g, v, c, dy + 1, False)
        _tronco(g, v, c, dy + 1, frente=True)
        g.ret(1, 2 + dy, 2, 9, c["sombra"])
        g.ret(13, 2 + dy, 2, 9, c["sombra"])
        g.ret(1, 1 + dy, 2, 1, c["pele"])
        g.ret(13, 1 + dy, 2, 1, c["pele"])
        g.ret(4, 17, 8, 3, CALCA)
        return g

    if anim == "andar_cima":
        dy = 1 if quadro in (1, 3) else 0
        _cabeca_costas(g, v, c, dy)
        _tronco(g, v, c, dy, frente=False)
        _bracos(g, c, dy, {0: 0, 1: 1, 2: 0, 3: -1}[quadro])
        _pernas_frente(g, quadro)
        return g

    # frente: idle, andar_baixo, falando
    if anim == "idle_baixo":
        dy = quadro % 2  # respiração: sobe e desce 1 px
        _cabeca_frente(g, v, c, dy, False)
        _tronco(g, v, c, dy, frente=True)
        _bracos(g, c, dy, 0)
        _pernas_frente(g, 0)
    elif anim == "falando":
        _cabeca_frente(g, v, c, 0, boca_aberta=quadro % 2 == 0)
        _tronco(g, v, c, 0, frente=True)
        _bracos(g, c, 0, 0, gesto=quadro % 2 == 0)
        _pernas_frente(g, 0)
    else:
        dy = 1 if quadro in (1, 3) else 0
        _cabeca_frente(g, v, c, dy, False)
        _tronco(g, v, c, dy, frente=True)
        _bracos(g, c, dy, {0: 0, 1: 1, 2: 0, 3: -1}[quadro])
        _pernas_frente(g, quadro)
    if anim != "falando":
        _item_frente(g, v)
    return g


def _para_superficie(g: _Grade) -> pygame.Surface:
    """Grade -> superfície 18×26 com contorno escuro de 1 px."""
    sup = pygame.Surface((QW, QH), pygame.SRCALPHA)
    cheio = [[g.px[y][x] is not None for x in range(W)] for y in range(H)]
    for y in range(-1, H + 1):
        for x in range(-1, W + 1):
            dentro = 0 <= x < W and 0 <= y < H and cheio[y][x]
            if dentro:
                sup.set_at((x + 1, y + 1), g.px[y][x])  # type: ignore[arg-type]
                continue
            vizinho = any(
                0 <= x + dx < W and 0 <= y + dy < H and cheio[y + dy][x + dx]
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
            )
            if vizinho:
                sup.set_at((x + 1, y + 1), ESCURO)
    return sup


def gerar_folha(agent_id: str) -> pygame.Surface:
    v = VISUAIS.get(agent_id, VISUAL_PADRAO)
    folha = pygame.Surface((QW * COLUNAS, QH * len(ANIMACOES)), pygame.SRCALPHA)
    for anim, (linha, n) in ANIMACOES.items():
        for quadro in range(n):
            folha.blit(_para_superficie(_desenhar(v, anim, quadro)), (quadro * QW, linha * QH))
    return folha


def caminho_cache(agent_id: str) -> Path:
    return PASTA_CACHE / f"{agent_id}_v{VERSAO}.png"


def carregar_folha(agent_id: str, *, pasta_custom: Path = PASTA_CUSTOM,
                   pasta_cache: Path = PASTA_CACHE) -> pygame.Surface:
    """Custom (do usuário) > cache em disco > gera agora e grava no cache."""
    custom = pasta_custom / f"{agent_id}.png"
    if custom.exists():
        folha = pygame.image.load(str(custom))
        if folha.get_size() == (QW * COLUNAS, QH * len(ANIMACOES)):
            return folha
    cache = pasta_cache / f"{agent_id}_v{VERSAO}.png"
    if cache.exists():
        try:
            return pygame.image.load(str(cache))
        except pygame.error:
            pass
    folha = gerar_folha(agent_id)
    try:
        pasta_cache.mkdir(parents=True, exist_ok=True)
        pygame.image.save(folha, str(cache))
    except (OSError, pygame.error):
        pass  # sem permissão de escrita: segue com a folha em memória
    return folha


class Sprites:
    """Quadros já recortados e escalados (escala inteira, sem suavizar)."""

    def __init__(self, escala: int = ESCALA) -> None:
        self.escala = escala
        self._quadros: dict[str, dict[str, list[pygame.Surface]]] = {}

    def quadros(self, agent_id: str, anim: str) -> list[pygame.Surface]:
        if agent_id not in self._quadros:
            folha = carregar_folha(agent_id)
            por_anim: dict[str, list[pygame.Surface]] = {}
            for nome, (linha, n) in ANIMACOES.items():
                lista = []
                for q in range(n):
                    recorte = folha.subsurface(pygame.Rect(q * QW, linha * QH, QW, QH)).copy()
                    lista.append(pygame.transform.scale(recorte, (QW * self.escala, QH * self.escala)))
                por_anim[nome] = lista
            self._quadros[agent_id] = por_anim
        return self._quadros[agent_id].get(anim) or self._quadros[agent_id]["idle_baixo"]

    def quadro(self, agent_id: str, anim: str, t: float, fps: float = 6.0) -> pygame.Surface:
        lista = self.quadros(agent_id, anim)
        return lista[indice_quadro(anim, t, fps)]


def indice_quadro(anim: str, t: float, fps: float) -> int:
    """Qual quadro da animação está na tela no instante ``t`` (o gorro usa o mesmo índice)."""
    return int(t * fps) % ANIMACOES.get(anim, ANIMACOES["idle_baixo"])[1]


def cores_da_folha(folha: pygame.Surface) -> set[Cor]:
    cores: set[Cor] = set()
    w, h = folha.get_size()
    for y in range(h):
        for x in range(w):
            r, g, b, a = folha.get_at((x, y))
            if a:
                cores.add((r, g, b))
    return cores


def gerar_todos(ids: Iterable[str]) -> list[Path]:
    PASTA_CACHE.mkdir(parents=True, exist_ok=True)
    saidas = []
    for agent_id in ids:
        carregar_folha(agent_id)
        saidas.append(caminho_cache(agent_id))
    return saidas
