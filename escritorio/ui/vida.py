"""Vida no escritório: para onde cada funcionário anda e o que ele está fazendo.

Roda só na UI (60 FPS) e nunca espera o orquestrador. O ESTADO de cada agente
vem do snapshot (trabalho real); aqui decidimos o DESTINO e a ANIMAÇÃO:

    TRABALHANDO          -> senta no posto e digita
    PARADO / ERRO        -> senta no posto (parado)
    REUNIÃO              -> anda até uma cadeira da sala de reunião
    ESPERANDO APROVAÇÃO  -> anda até a fila na porta do Diretor (ícone "!")
    AGUARDANDO IA        -> senta no posto com ampulheta

Conversas e entregas (eventos do orquestrador) viram caminhadas de verdade:
os agentes se encontram, os balões aparecem e cada um volta ao seu lugar.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from ..orquestrador.agents import AGENT_POSITIONS
from .planta import FILA_DIRETOR, LUGARES_REUNIAO, PONTO_PORTA, grade

VELOCIDADE = 70.0            # px/s
CHEGOU = 2.0                 # distância para considerar "no destino"
DURACAO_FALA = 2.6           # cada fala de conversa
DURACAO_BALAO = 5.0          # balão avulso (entrega, aviso)
MAX_CONVERSAS = 2
COOLDOWN_CONVERSA = 240.0
ESPERA_COLISAO = 0.6
ASSENTO_DIRETOR = (760, 474)

STATUS_SENTADO = {"TRABALHANDO", "PARADO", "ERRO", "AGUARDANDO IA"}


def assento(agent_id: str) -> tuple[int, int]:
    """Onde o boneco é DESENHADO quando está sentado (atrás da mesa)."""
    if agent_id == "diretor":
        return ASSENTO_DIRETOR
    x, y = AGENT_POSITIONS.get(agent_id, (0, 0))
    return x, y - 10


@dataclass
class Fala:
    texto: str
    ate: float
    tom: str = "normal"   # normal | discussao | briga (muda a cor do balão)


@dataclass
class Ator:
    id: str
    x: float
    y: float
    status: str = "PARADO"
    paused: bool = False
    caminho: list[tuple[int, int]] = field(default_factory=list)
    destino: tuple[int, int] | None = None
    direcao: str = "baixo"
    andando: bool = False
    t_anim: float = 0.0
    fala: Fala | None = None
    missao: str | None = None          # "conversa" | "entrega" | "volta" | "chegando" | "saindo"
    destino_missao: tuple[int, int] | None = None
    espera_colisao: float = 0.0
    ultima_conversa: float = -1e9

    @property
    def sentado(self) -> bool:
        return (not self.andando and self.missao is None and self.status in STATUS_SENTADO
                and self.destino == AGENT_POSITIONS.get(self.id))

    def animacao(self) -> str:
        if self.andando:
            return f"andar_{self.direcao}"
        if self.fala is not None:
            return "falando"
        if self.sentado and self.status == "TRABALHANDO" and not self.paused:
            return "digitando"
        return "idle_baixo"

    def pos_desenho(self) -> tuple[int, int]:
        if self.sentado:
            return assento(self.id)
        return int(self.x), int(self.y)


@dataclass
class Conversa:
    a: str
    b: str
    falas: list[tuple[str, str]]
    encontro: tuple[int, int]
    inicio: float
    fase: str = "indo"                 # indo -> falando -> fim
    tom: str = "normal"
    indice: int = 0
    proxima_fala: float = 0.0


class VidaEscritorio:
    def __init__(self) -> None:
        self.atores: dict[str, Ator] = {}
        self.conversas: list[Conversa] = []
        self.feed: deque[str] = deque(maxlen=30)
        self.agora = 0.0
        self._pendente_entrega: dict[str, str] = {}
        self._sincronizou = False
        # Último nome/cargo conhecido de cada um (quem está saindo já não vem no snapshot).
        self.ultimos_dados: dict[str, dict[str, Any]] = {}

    # ----------------------------------------------------------- sincronização

    def sincronizar(self, agentes: list[dict[str, Any]]) -> None:
        posicoes = dict(AGENT_POSITIONS)  # cópia: o RH muda a equipe em outra thread
        vistos = set()
        for item in agentes:
            aid = str(item.get("id", ""))
            if aid not in posicoes:
                continue
            vistos.add(aid)
            self.ultimos_dados[aid] = {"name": item.get("name", aid), "role": item.get("role", "")}
            ator = self.atores.get(aid)
            if ator is None:
                x, y = posicoes[aid]
                if self._sincronizou:
                    # Contratado agora: entra pela porta e caminha até a mesa nova.
                    ator = Ator(aid, float(PONTO_PORTA[0]), float(PONTO_PORTA[1]))
                    ator.missao = "chegando"
                    ator.fala = Fala("Oi, pessoal! Cheguei.", self.agora + DURACAO_BALAO)
                    self.atores[aid] = ator
                    self._ir(ator, (x, y), missao=True)
                    self.feed.append(f"{item.get('name', aid)} chegou ao escritório")
                else:
                    ator = Ator(aid, float(x), float(y))
                    ator.destino = (x, y)
                    self.atores[aid] = ator
            ator.status = str(item.get("status", "PARADO"))
            ator.paused = bool(item.get("paused"))
        for aid in list(self.atores):
            if aid in vistos:
                continue
            ator = self.atores[aid]
            if not self._sincronizou or aid in posicoes:
                if aid not in posicoes:
                    del self.atores[aid]
                continue
            if ator.missao != "saindo":
                # Saiu da equipe: caminha até a porta, se despede e some.
                ator.missao = "saindo"
                ator.fala = Fala("Tchau, pessoal!", self.agora + DURACAO_BALAO)
                self._pendente_entrega.pop(aid, None)
                self._ir(ator, PONTO_PORTA, missao=True)
        if agentes:
            self._sincronizou = True

    def destino_por_status(self, ator: Ator) -> tuple[int, int]:
        if ator.status == "REUNIÃO":
            em_reuniao = sorted(a.id for a in self.atores.values() if a.status == "REUNIÃO")
            return LUGARES_REUNIAO[em_reuniao.index(ator.id) % len(LUGARES_REUNIAO)]
        if ator.status == "ESPERANDO APROVAÇÃO" and ator.id != "diretor":
            fila = sorted(a.id for a in self.atores.values()
                          if a.status == "ESPERANDO APROVAÇÃO" and a.id != "diretor")
            return FILA_DIRETOR[fila.index(ator.id) % len(FILA_DIRETOR)]
        return AGENT_POSITIONS.get(ator.id, (int(ator.x), int(ator.y)))

    # ----------------------------------------------------------- eventos

    def livre_para_conversar(self, aid: str) -> bool:
        ator = self.atores.get(aid)
        return (ator is not None and ator.missao is None and not ator.paused
                and ator.status in ("TRABALHANDO", "PARADO")
                and self.agora - ator.ultima_conversa >= COOLDOWN_CONVERSA)

    def iniciar_conversa(self, a: str, b: str, falas: list[tuple[str, str]], resumo: str = "",
                         tom: str = "normal") -> bool:
        """Dois agentes se encontram e conversam. Recusa se exceder os limites."""
        ativas = [c for c in self.conversas if c.fase != "fim"]
        if len(ativas) >= MAX_CONVERSAS or a == b:
            return False
        if not (self.livre_para_conversar(a) and self.livre_para_conversar(b)):
            return False
        if a not in AGENT_POSITIONS or b not in AGENT_POSITIONS:
            return False
        pa, pb = AGENT_POSITIONS[a], AGENT_POSITIONS[b]
        meio = ((pa[0] + pb[0]) // 2, (pa[1] + pb[1]) // 2)
        encontro = ponto_aberto(meio)
        conversa = Conversa(a, b, falas[:4], encontro, self.agora, tom=tom)
        self.conversas.append(conversa)
        for aid, dx in ((a, -14), (b, 14)):
            ator = self.atores[aid]
            ator.missao = "conversa"
            ator.ultima_conversa = self.agora
            alvo = ponto_aberto((encontro[0] + dx, encontro[1]), raio_max=2)
            self._ir(ator, alvo, missao=True)
        if resumo:
            self.feed.append(resumo)
        return True

    def falar_no_lugar(self, a: str, b: str, falas: list[tuple[str, str]], resumo: str = "",
                       tom: str = "discussao") -> bool:
        """Discussão/briga sem caminhada: cada um fala de onde está (não espera ninguém ficar livre)."""
        if a not in self.atores or b not in self.atores or not falas:
            return False
        ponto = (int(self.atores[a].x), int(self.atores[a].y))
        self.conversas.append(Conversa(a, b, falas[:4], ponto, self.agora, fase="falando",
                                       proxima_fala=self.agora, tom=tom))
        if resumo:
            self.feed.append(resumo)
        return True

    def entrega(self, de: str, para: str, texto: str) -> bool:
        """Quem entrega anda até a mesa do outro, fala e volta."""
        ator = self.atores.get(de)
        if ator is None or para not in AGENT_POSITIONS or ator.missao is not None:
            return False
        g = grade()
        px, py = AGENT_POSITIONS[para]
        alvo = g.centro(g.livre_mais_proxima(g.celula((px + 34, py + 6))))
        ator.missao = "entrega"
        ator.fala = None
        self._pendente_entrega[de] = texto
        self._ir(ator, alvo, missao=True)
        self.feed.append(f"{_nome(de)} → {_nome(para)}: {texto}")
        return True

    def balao(self, aid: str, texto: str, duracao: float = DURACAO_BALAO) -> None:
        ator = self.atores.get(aid)
        if ator is not None:
            ator.fala = Fala(texto, self.agora + duracao)

    # ----------------------------------------------------------- movimento

    def _ir(self, ator: Ator, alvo: tuple[int, int], *, missao: bool = False) -> None:
        if missao:
            ator.destino_missao = alvo
        else:
            ator.destino = alvo
        if math.hypot(ator.x - alvo[0], ator.y - alvo[1]) <= CHEGOU:
            ator.caminho = []
            return
        ator.caminho = grade().caminho((ator.x, ator.y), alvo)

    def atualizar(self, dt: float, agora: float | None = None) -> None:
        self.agora = self.agora + dt if agora is None else agora
        dt = min(dt, 0.1)  # se a janela travar, ninguém "teleporta"
        for ator in self.atores.values():
            if ator.missao is None:
                alvo = self.destino_por_status(ator)
                if alvo != ator.destino or (not ator.caminho and self._longe(ator, alvo)):
                    self._ir(ator, alvo)
            self._mover(ator, dt)
            ator.t_anim += dt
            if ator.fala is not None and self.agora >= ator.fala.ate:
                ator.fala = None
        self._atualizar_missoes()

    @staticmethod
    def _longe(ator: Ator, alvo: tuple[int, int]) -> bool:
        return math.hypot(ator.x - alvo[0], ator.y - alvo[1]) > CHEGOU

    def _mover(self, ator: Ator, dt: float) -> None:
        if not ator.caminho:
            ator.andando = False
            return
        if ator.espera_colisao > 0:
            ator.espera_colisao -= dt
            ator.andando = False
            return
        alvo = ator.caminho[0]
        dx, dy = alvo[0] - ator.x, alvo[1] - ator.y
        dist = math.hypot(dx, dy)
        if dist <= CHEGOU:
            ator.x, ator.y = float(alvo[0]), float(alvo[1])
            ator.caminho.pop(0)
            ator.andando = bool(ator.caminho)
            return
        passo = min(dist, VELOCIDADE * dt)
        nx, ny = ator.x + dx / dist * passo, ator.y + dy / dist * passo
        # desvio simples: se alguém está logo à frente, quem tem id "maior" espera um pouco
        for outro in self.atores.values():
            if outro is ator or outro.sentado:
                continue
            if math.hypot(outro.x - nx, outro.y - ny) < 12 and outro.id < ator.id \
                    and math.hypot(outro.x - ator.x, outro.y - ator.y) > math.hypot(outro.x - nx, outro.y - ny):
                ator.espera_colisao = ESPERA_COLISAO
                ator.andando = False
                return
        ator.x, ator.y = nx, ny
        ator.andando = True
        ator.direcao = ("dir" if dx > 0 else "esq") if abs(dx) > abs(dy) else ("baixo" if dy > 0 else "cima")

    def _chegou_missao(self, ator: Ator) -> bool:
        return ator.destino_missao is not None and not ator.caminho and not self._longe(ator, ator.destino_missao)

    def _atualizar_missoes(self) -> None:
        # chegadas e saídas (RH)
        for aid, ator in list(self.atores.items()):
            if ator.missao == "chegando" and (self._chegou_missao(ator) or not ator.caminho):
                ator.missao = None
                ator.destino_missao = None
                ator.destino = None
            elif ator.missao == "saindo" and (self._chegou_missao(ator) or not ator.caminho):
                del self.atores[aid]
        # entregas
        pendentes = self._pendente_entrega
        for aid, texto in list(pendentes.items()):
            ator = self.atores.get(aid)
            if ator is None:
                del pendentes[aid]
                continue
            if ator.missao == "entrega" and self._chegou_missao(ator):
                ator.fala = Fala(texto, self.agora + DURACAO_BALAO)
                ator.missao = "volta"
                del pendentes[aid]
        for ator in self.atores.values():
            if ator.missao == "volta" and ator.fala is None:
                ator.missao = None
                ator.destino_missao = None
                ator.destino = None  # força recalcular o destino pelo status

        # conversas
        for conversa in self.conversas:
            a, b = self.atores.get(conversa.a), self.atores.get(conversa.b)
            if a is None or b is None:
                conversa.fase = "fim"
            if conversa.fase == "indo":
                prontos = self._chegou_missao(a) and self._chegou_missao(b)  # type: ignore[arg-type]
                if prontos or self.agora - conversa.inicio > 15:
                    conversa.fase = "falando"
                    conversa.proxima_fala = self.agora
            if conversa.fase == "falando" and self.agora >= conversa.proxima_fala:
                if conversa.indice < len(conversa.falas):
                    quem, texto = conversa.falas[conversa.indice]
                    for ator in (a, b):
                        if ator is not None:
                            ator.fala = None
                    falante = self.atores.get(quem)
                    if falante is not None:
                        falante.fala = Fala(texto, self.agora + DURACAO_FALA, tom=conversa.tom)
                    conversa.indice += 1
                    conversa.proxima_fala = self.agora + DURACAO_FALA
                else:
                    conversa.fase = "fim"
            if conversa.fase == "fim":
                for ator in (a, b):
                    if ator is not None and ator.missao == "conversa":
                        ator.missao = None
                        ator.destino_missao = None
                        ator.destino = None
        self.conversas = [c for c in self.conversas if c.fase != "fim"]


def ponto_aberto(p: tuple[int, int], raio_max: int = 14) -> tuple[int, int]:
    """Ponto livre mais próximo que NÃO fica colado na frente de uma mesa.

    Serve para encontros: ninguém deve conversar "em cima" do tampo de uma mesa.
    """
    from .planta import mesas

    g = grade()
    zonas = [m.inflate(24, 44) for m in mesas().values()]
    base = g.celula(p)
    for raio in range(0, raio_max + 1):
        candidatos = [(base[0] + dx, base[1] + dy) for dx in range(-raio, raio + 1)
                      for dy in range(-raio, raio + 1) if max(abs(dx), abs(dy)) == raio]
        candidatos.sort(key=lambda c: (c[0] - base[0]) ** 2 + (c[1] - base[1]) ** 2)
        for c in candidatos:
            if g.livre(c) and not any(z.collidepoint(g.centro(c)) for z in zonas):
                return g.centro(c)
    return g.centro(g.livre_mais_proxima(base))


def _nome(aid: str) -> str:
    from ..orquestrador.agents import AGENT_DEFINITIONS

    for item in AGENT_DEFINITIONS:
        if item["id"] == aid:
            return item["name"]
    return aid
