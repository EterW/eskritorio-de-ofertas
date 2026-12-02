"""Planta do escritório: fonte única para DESENHO e COLISÃO.

Coordenadas da cena (as mesmas de ``AGENT_POSITIONS``). A cena desenha as
mesas, salas e portas daqui, e a navegação usa os mesmos retângulos como
obstáculos. Assim nunca acontece de alguém atravessar uma mesa desenhada.
"""

from __future__ import annotations

import heapq
from functools import lru_cache

import pygame

from ..orquestrador.agents import AGENT_POSITIONS, POSTOS

CELULA = 8                      # lado de cada célula da grade de navegação
LARGURA_CENA = 920
ALTURA_CENA = 620
# Parede do fundo: um painel a cada PAREDE_PASSO px; cada painel tem uma janela, exceto o do quadro de metas
# e o do relógio.
PAREDE_X0, PAREDE_PASSO = 20, 64
PAINEL_RELOGIO_X = 532
PAINEL_METAS_X = 84
JANELA_DX, JANELA_Y, JANELA_W, JANELA_H = 8, 52, 46, 34
PISO_Y_MIN = 182                # acima disso é parede (exceto dentro da sala de reunião)

SALA_REUNIAO = pygame.Rect(615, 92, 260, 175)
PORTA_REUNIAO = pygame.Rect(712, 255, 60, 16)      # abertura na parede de baixo
SALA_DIRETOR = pygame.Rect(650, 385, 230, 210)
PORTA_DIRETOR = pygame.Rect(642, 468, 16, 56)      # abertura na parede da esquerda
ARQUIVOS = pygame.Rect(20, 425, 115, 145)
PORTA_SAIDA = pygame.Rect(17, 245, 42, 83)
MESA_DIRETOR = pygame.Rect(698, 455, 125, 42)
MESA_REUNIAO = pygame.Rect(685, 150, 120, 42)

# Cadeiras em volta da mesa de reunião (onde quem está em REUNIÃO fica).
LUGARES_REUNIAO: list[tuple[int, int]] = [
    (672, 186), (700, 214), (745, 222), (790, 214), (818, 186), (745, 140),
]
# Fila de espera na porta do Diretor (ESPERANDO APROVAÇÃO).
FILA_DIRETOR: list[tuple[int, int]] = [(626, 500), (606, 520), (606, 480), (586, 500), (586, 540), (586, 460)]

# Onde quem chega aparece e para onde quem vai embora caminha (na frente da porta de saída).
PONTO_PORTA: tuple[int, int] = (78, 300)

PLANTAS: list[tuple[int, int]] = [(150, 205), (590, 205), (896, 376), (300, 590), (858, 572)]

# ===== Móveis de escritório (Fase I2). O retângulo é a PEGADA no chão (colisão);
# o desenho sobe a partir dela. Ficam nos espaços livres, longe das passagens.
COPA_BALCAO = pygame.Rect(172, 186, 84, 20)       # balcão com máquina de café
BEBEDOURO = pygame.Rect(593, 236, 16, 14)
ESTANTE_ENTRADA = pygame.Rect(26, 216, 84, 14)     # estante de livros perto da porta
IMPRESSORA = pygame.Rect(54, 382, 46, 20)
SOFA = pygame.Rect(792, 332, 96, 22)              # canto de descanso, abaixo da reunião
MESINHA = pygame.Rect(812, 302, 60, 14)
ESTANTE_DIRETOR = pygame.Rect(836, 440, 34, 14)
# Só piso (sem colisão)
TAPETE_DESCANSO = pygame.Rect(780, 288, 122, 76)

MOVEIS: tuple[pygame.Rect, ...] = (COPA_BALCAO, BEBEDOURO, ESTANTE_ENTRADA, IMPRESSORA, SOFA, MESINHA,
                                   ESTANTE_DIRETOR)


def _tampo(pos: tuple[int, int]) -> pygame.Rect:
    x, y = pos
    return pygame.Rect(x - 30, y - 12, 66, 15)


def mesa_do_posto(agent_id: str) -> pygame.Rect | None:
    """Retângulo do tampo da mesa de cada agente (o Diretor usa a mesa da sala)."""
    if agent_id == "diretor" or agent_id not in AGENT_POSITIONS:
        return None
    return _tampo(AGENT_POSITIONS[agent_id])


def mesas() -> dict[str, pygame.Rect]:
    """Todas as mesas do salão. Chave = quem senta nela, ou o id da vaga se estiver livre."""
    ocupante = {pos: aid for aid, pos in dict(AGENT_POSITIONS).items() if aid != "diretor"}  # cópia: muda em outra thread
    return {ocupante.get(pos, pid): _tampo(pos) for pid, pos in POSTOS.items()}


def _paredes(sala: pygame.Rect, porta: pygame.Rect, espessura: int = 6) -> list[pygame.Rect]:
    lados = [
        pygame.Rect(sala.x, sala.y, sala.width, espessura),
        pygame.Rect(sala.x, sala.bottom - espessura, sala.width, espessura),
        pygame.Rect(sala.x, sala.y, espessura, sala.height),
        pygame.Rect(sala.right - espessura, sala.y, espessura, sala.height),
    ]
    resultado: list[pygame.Rect] = []
    for lado in lados:
        if not lado.colliderect(porta):
            resultado.append(lado)
            continue
        # recorta a abertura da porta do lado da parede
        if lado.width > lado.height:  # horizontal
            if porta.x > lado.x:
                resultado.append(pygame.Rect(lado.x, lado.y, porta.x - lado.x, lado.height))
            if porta.right < lado.right:
                resultado.append(pygame.Rect(porta.right, lado.y, lado.right - porta.right, lado.height))
        else:
            if porta.y > lado.y:
                resultado.append(pygame.Rect(lado.x, lado.y, lado.width, porta.y - lado.y))
            if porta.bottom < lado.bottom:
                resultado.append(pygame.Rect(lado.x, porta.bottom, lado.width, lado.bottom - porta.bottom))
    return resultado


def obstaculos() -> list[pygame.Rect]:
    obs = list(mesas().values())
    obs += [MESA_DIRETOR, MESA_REUNIAO, ARQUIVOS, PORTA_SAIDA]
    obs += _paredes(SALA_REUNIAO, PORTA_REUNIAO)
    obs += _paredes(SALA_DIRETOR, PORTA_DIRETOR)
    obs += [pygame.Rect(px - 8, py - 6, 16, 12) for px, py in PLANTAS]
    obs += list(MOVEIS)
    return obs


# ===== Grade e A* =====

class Grade:
    def __init__(self) -> None:
        self.cols = LARGURA_CENA // CELULA
        self.linhas = ALTURA_CENA // CELULA
        self.bloqueada = [[False] * self.cols for _ in range(self.linhas)]
        # Os pés do boneco ocupam ~10×6 px: inflar os obstáculos evita "raspar" na mesa.
        tampos = {tuple(_tampo(pos)) for pos in POSTOS.values()}
        for rect in obstaculos():
            if tuple(rect) in tampos:
                # Mesa de agente: bloqueia só a metade de trás do tampo. A frente fica
                # livre porque é onde o boneco senta (os pés ficam sob a borda da mesa).
                r = pygame.Rect(rect.x - 2, rect.y - 4, rect.width + 4, 10)
            else:
                r = rect.inflate(8, 6)
            for cy in range(max(0, r.top // CELULA), min(self.linhas, (r.bottom - 1) // CELULA + 1)):
                for cx in range(max(0, r.left // CELULA), min(self.cols, (r.right - 1) // CELULA + 1)):
                    self.bloqueada[cy][cx] = True
        for cy in range(self.linhas):
            for cx in range(self.cols):
                x, y = self.centro((cx, cy))
                dentro_reuniao = SALA_REUNIAO.inflate(-12, -12).collidepoint(x, y)
                if (y < PISO_Y_MIN and not dentro_reuniao) or x < 12 or x > LARGURA_CENA - 12 or y > ALTURA_CENA - 8:
                    self.bloqueada[cy][cx] = True
        # postos, cadeiras e filas são sempre alcançáveis (o boneco fica "na frente" da mesa)
        for ponto in [*AGENT_POSITIONS.values(), *POSTOS.values(), *LUGARES_REUNIAO, *FILA_DIRETOR, PONTO_PORTA]:
            cx, cy = self.celula(ponto)
            if 0 <= cy < self.linhas and 0 <= cx < self.cols:
                self.bloqueada[cy][cx] = False

    def celula(self, p: tuple[float, float]) -> tuple[int, int]:
        return int(p[0]) // CELULA, int(p[1]) // CELULA

    def centro(self, c: tuple[int, int]) -> tuple[int, int]:
        return c[0] * CELULA + CELULA // 2, c[1] * CELULA + CELULA // 2

    def livre(self, c: tuple[int, int]) -> bool:
        return 0 <= c[0] < self.cols and 0 <= c[1] < self.linhas and not self.bloqueada[c[1]][c[0]]

    def livre_mais_proxima(self, c: tuple[int, int]) -> tuple[int, int]:
        if self.livre(c):
            return c
        for raio in range(1, 12):
            for dx in range(-raio, raio + 1):
                for dy in (-raio, raio):
                    for cand in ((c[0] + dx, c[1] + dy), (c[0] + dy, c[1] + dx)):
                        if self.livre(cand):
                            return cand
        return c

    def caminho(self, origem: tuple[float, float], destino: tuple[float, float]) -> list[tuple[int, int]]:
        """A* em 8 direções. Devolve pontos (coordenadas da cena) até o destino exato."""
        ini = self.livre_mais_proxima(self.celula(origem))
        fim = self.livre_mais_proxima(self.celula(destino))
        if ini == fim:
            return [(int(destino[0]), int(destino[1]))]
        aberto: list[tuple[float, int, tuple[int, int]]] = [(0.0, 0, ini)]
        veio: dict[tuple[int, int], tuple[int, int]] = {}
        custo = {ini: 0.0}
        contador = 0
        passos = ((1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
                  (1, 1, 1.414), (1, -1, 1.414), (-1, 1, 1.414), (-1, -1, 1.414))
        while aberto:
            _, _, atual = heapq.heappop(aberto)
            if atual == fim:
                break
            for dx, dy, c in passos:
                viz = (atual[0] + dx, atual[1] + dy)
                if not self.livre(viz):
                    continue
                if dx and dy and not (self.livre((atual[0] + dx, atual[1])) and self.livre((atual[0], atual[1] + dy))):
                    continue  # não corta quina de obstáculo
                novo = custo[atual] + c
                if novo < custo.get(viz, 1e9):
                    custo[viz] = novo
                    veio[viz] = atual
                    h = max(abs(viz[0] - fim[0]), abs(viz[1] - fim[1]))
                    contador += 1
                    heapq.heappush(aberto, (novo + h, contador, viz))
        if fim not in veio:
            return []  # sem caminho: quem chama decide (fica parado)
        celulas = [fim]
        while celulas[-1] != ini:
            celulas.append(veio[celulas[-1]])
        celulas.reverse()
        pontos = [self.centro(c) for c in _simplificar(celulas)[1:]]
        pontos.append((int(destino[0]), int(destino[1])))
        return pontos


def _simplificar(celulas: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Remove células intermediárias em linha reta (movimento mais natural)."""
    if len(celulas) < 3:
        return celulas
    saida = [celulas[0]]
    for i in range(1, len(celulas) - 1):
        a, b, c = saida[-1], celulas[i], celulas[i + 1]
        if (b[0] - a[0], b[1] - a[1]) != (c[0] - b[0], c[1] - b[1]):
            saida.append(b)
    saida.append(celulas[-1])
    return saida


@lru_cache(maxsize=1)
def grade() -> Grade:
    return Grade()
