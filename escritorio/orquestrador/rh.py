"""RH do escritório: carga de trabalho, estresse, contratações, demissões e discussões.

Regras (todas com limite, para o escritório não virar bagunça):

* **Fila de trabalho.** Coletas, rodadas do pipeline, pedidos ao Diretor e planos
  colocam tarefas na fila. Cada pessoa trabalhando tira ~0,15 tarefa/min.
* **Contratar.** Se a fila passar de 12 min de trabalho por 90 s seguidos e houver
  mesa livre, o RH contrata do catálogo (agency-agents) a área mais em falta.
* **Pedir demissão por esgotamento.** Estresse em 90+ por 90 s seguidos.
* **Pedir demissão por falta de trabalho.** Fila vazia há 10 min e a pessoa parada
  há 8 min.
* **Discussão / briga.** Perfis que batem de frente (ex.: acelerado × detalhista)
  e estressados discutem; se os dois estão acima de 75, vira briga. Discutir
  aumenta o estresse e diminui a satisfação.
* O **núcleo** (Diretor, Minerador, Verificador, Compliance, Tesoureiro, Mensageiro)
  nunca sai. A equipe nunca fica abaixo de 8 pessoas nem acima do número de mesas.
* Intervalos mínimos: 3 min entre contratações automáticas, 10 min entre demissões
  automáticas, 2,5 min entre discussões.

Este módulo é lógica pura (sem pygame, sem banco): o orquestrador chama
``observar``/``decidir`` e aplica as decisões.
"""

from __future__ import annotations

import random
import time
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .catalogo_rh import AREAS, CATALOGO, PERFIL_ORIGINAL, PERFIS, POR_ID, Vaga

CAPACIDADE_POR_PESSOA = 0.15          # tarefas por minuto
MIN_FILA_PARA_CONTRATAR = 12.0        # minutos de trabalho acumulado
SEGURAR_ALTA_S = 90.0
ESGOTAMENTO = 90.0
SEGURAR_ESGOTAMENTO_S = 90.0
FILA_VAZIA_S = 600.0
OCIOSO_PARA_SAIR_S = 480.0
INTERVALO_CONTRATACAO_S = 180.0
INTERVALO_DEMISSAO_S = 600.0
INTERVALO_DISCUSSAO_S = 150.0


@dataclass
class Humor:
    estresse: float = 25.0
    satisfacao: float = 75.0
    ocioso_s: float = 0.0
    esgotado_s: float = 0.0

    def to_dict(self) -> dict[str, float]:
        return {"estresse": round(self.estresse), "satisfacao": round(self.satisfacao),
                "ocioso_min": round(self.ocioso_s / 60, 1)}


@dataclass
class Decisao:
    tipo: str                      # contratacao | demissao | discussao
    agente: str = ""
    outro: str = ""
    motivo: str = ""
    vaga: Vaga | None = None
    briga: bool = False
    falas: list[tuple[str, str]] = field(default_factory=list)


def perfil_de(aid: str, vagas_por_agente: dict[str, str]) -> tuple[str, str]:
    """(perfil, área) de qualquer funcionário: original ou contratado."""
    if aid in vagas_por_agente and vagas_por_agente[aid] in POR_ID:
        v = POR_ID[vagas_por_agente[aid]]
        return v.perfil, v.area
    return PERFIL_ORIGINAL.get(aid, ("calmo", "equipe"))


# Falas de discussão por par de perfis (sem números: nada a inventar).
FALAS = {
    frozenset({"acelerado", "detalhista"}): (
        ("Bora subir essa oferta hoje, o mercado não espera!", "Sem conferir a margem eu não assino nada."),
        ("Você trava tudo com essa planilha!", "E você vai queimar o caixa no impulso!"),
    ),
    frozenset({"acelerado", "cetico"}): (
        ("Essa oferta tá escalando, vamos entrar.", "Escalando segundo quem? Cadê a prova?"),
        ("Se for esperar prova de tudo, a gente perde a onda!", "Prefiro perder a onda do que perder dinheiro!"),
    ),
    frozenset({"criativo", "detalhista"}): (
        ("Esse criativo novo ficou incrível.", "Ficou bonito, mas a promessa passa do limite."),
        ("Você corta toda ideia boa!", "Eu corto o que dá bloqueio na conta!"),
    ),
    frozenset({"criativo", "cetico"}): (
        ("Sem ousadia ninguém clica no anúncio.", "Ousadia sem prova é pedir pra ser bloqueado."),
        ("Assim não dá pra trabalhar!", "Então traz evidência que eu aprovo!"),
    ),
}
FALAS_CANSACO = (
    ("Tô com trabalho demais aqui, alguém me ajuda?", "Todo mundo está no limite, respira."),
    ("Não dá pra fazer tudo ao mesmo tempo!", "Ninguém pediu tudo ao mesmo tempo, foca no principal!"),
)


def falas_discussao(a: str, b: str, perfil_a: str, perfil_b: str, briga: bool) -> list[tuple[str, str]]:
    par = FALAS.get(frozenset({perfil_a, perfil_b}), FALAS_CANSACO)
    linha = par[1] if briga else par[0]
    # quem tem o primeiro perfil do par fala primeiro
    primeiro, segundo = (a, b)
    if par is not FALAS_CANSACO:
        ordem = sorted({perfil_a, perfil_b}, key=lambda p: ("acelerado", "criativo", "cetico", "detalhista").index(p))
        if perfil_a != ordem[0]:
            primeiro, segundo = b, a
    falas = [(primeiro, linha[0]), (segundo, linha[1])]
    if briga:
        falas.append((primeiro, "Assim eu não fico nessa equipe!"))
    return falas


class MotorRH:
    def __init__(self, *, rng: random.Random | None = None, relogio: Callable[[], float] = time.monotonic,
                 automatico: bool = True, max_equipe: int = 15, min_equipe: int = 8,
                 nucleo: Iterable[str] = ()) -> None:
        self.rng = rng or random.Random()
        self.relogio = relogio
        self.automatico = automatico
        self.max_equipe = max_equipe
        self.min_equipe = min_equipe
        self.nucleo = frozenset(nucleo)
        self.humor: dict[str, Humor] = {}
        self.fila = 0.0
        self.trabalhando = 0
        self.presentes = 0       # pessoas não pausadas (base da capacidade esperada)
        self.vagas_por_agente: dict[str, str] = {}   # id do contratado -> id da vaga do catálogo
        self.eventos: deque[dict[str, Any]] = deque(maxlen=30)
        self._alta_desde: float | None = None
        self._vazia_desde: float | None = None
        inicio = self.relogio()
        self._ultima_contratacao = inicio - INTERVALO_CONTRATACAO_S
        self._ultima_demissao = inicio - INTERVALO_DEMISSAO_S
        self._ultima_discussao = inicio - INTERVALO_DISCUSSAO_S / 2

    # ------------------------------------------------------------ trabalho

    def adicionar_trabalho(self, quantidade: float) -> None:
        if quantidade > 0:
            self.fila = min(500.0, self.fila + quantidade)

    def capacidade_min(self) -> float:
        """Capacidade esperada da equipe (3 em cada 4 trabalhando), estável mesmo no início."""
        return max(1.0, self.presentes * 0.75) * CAPACIDADE_POR_PESSOA

    def minutos_de_fila(self) -> float:
        return self.fila / self.capacidade_min()

    def demanda(self) -> float:
        """0 = sem trabalho, 1 = afogado. Usado para a simulação dosar trabalho × pausa."""
        return max(0.0, min(1.0, self.minutos_de_fila() / (2 * MIN_FILA_PARA_CONTRATAR)))

    # ------------------------------------------------------------ observação

    def observar(self, agentes: list[dict[str, Any]], dt: float) -> None:
        dt = max(0.0, min(dt, 30.0))
        presentes = {str(a.get("id")) for a in agentes}
        for aid in list(self.humor):
            if aid not in presentes:
                del self.humor[aid]
        pressao = self.demanda()
        trabalhando = 0
        for a in agentes:
            aid = str(a.get("id"))
            h = self.humor.setdefault(aid, Humor())
            if a.get("paused"):
                h.ocioso_s = 0.0
                continue
            status = str(a.get("status", ""))
            mult = PERFIS.get(perfil_de(aid, self.vagas_por_agente)[0], PERFIS["calmo"])["estresse"]
            por_min = {"TRABALHANDO": 1.0 + 9.0 * pressao, "REUNIÃO": 1.0, "ERRO": 10.0,
                       "ESPERANDO APROVAÇÃO": 0.5}.get(status, -6.0)
            if por_min > 0:
                por_min *= mult
            h.estresse = max(0.0, min(100.0, h.estresse + por_min * dt / 60))
            if status == "TRABALHANDO":
                trabalhando += 1
                h.ocioso_s = 0.0
            elif status == "PARADO" and self.fila < 1:
                h.ocioso_s += dt
            else:
                h.ocioso_s = 0.0
            h.esgotado_s = h.esgotado_s + dt if h.estresse >= ESGOTAMENTO else 0.0
            alvo = 85 - max(0.0, h.estresse - 55) * 1.3 - min(35.0, h.ocioso_s / 60 * 4)
            h.satisfacao += (alvo - h.satisfacao) * min(1.0, dt / 120)
        self.trabalhando = trabalhando
        self.presentes = sum(1 for a in agentes if not a.get("paused"))
        self.fila = max(0.0, self.fila - trabalhando * CAPACIDADE_POR_PESSOA * dt / 60)
        agora = self.relogio()
        if self.minutos_de_fila() >= MIN_FILA_PARA_CONTRATAR:
            self._alta_desde = self._alta_desde if self._alta_desde is not None else agora
        else:
            self._alta_desde = None
        if self.fila < 1:
            self._vazia_desde = self._vazia_desde if self._vazia_desde is not None else agora
        else:
            self._vazia_desde = None

    # ------------------------------------------------------------ decisões

    def _vaga_em_falta(self, presentes: Iterable[str]) -> Vaga | None:
        usadas = set(self.vagas_por_agente.values())
        contagem = dict.fromkeys(AREAS, 0)
        for aid in presentes:
            contagem[perfil_de(aid, self.vagas_por_agente)[1]] = contagem.get(perfil_de(aid, self.vagas_por_agente)[1], 0) + 1
        media_estresse = (sum(h.estresse for h in self.humor.values()) / len(self.humor)) if self.humor else 0
        areas = [a for a in AREAS if a != "equipe"]
        if media_estresse >= 70:
            areas = ["equipe", *areas]  # equipe esgotada: primeiro alguém que cuide do clima
        else:
            areas.sort(key=lambda a: contagem.get(a, 0))
        for area in areas:
            livres = [v for v in CATALOGO if v.area == area and v.id not in usadas]
            if livres:
                return self.rng.choice(livres)
        return None

    def decidir(self, agentes: list[dict[str, Any]], mesas_livres: int) -> list[Decisao]:
        if not self.automatico:
            return []
        agora = self.relogio()
        presentes = [str(a.get("id")) for a in agentes]
        saiveis = [aid for aid in presentes if aid not in self.nucleo and aid in self.humor]
        decisoes: list[Decisao] = []

        # 1) esgotamento (prioridade: ninguém fica preso no limite)
        if agora - self._ultima_demissao >= INTERVALO_DEMISSAO_S and len(presentes) > self.min_equipe:
            esgotados = [aid for aid in saiveis if self.humor[aid].esgotado_s >= SEGURAR_ESGOTAMENTO_S]
            if esgotados:
                aid = max(esgotados, key=lambda x: self.humor[x].estresse)
                decisoes.append(Decisao("demissao", aid, motivo="esgotamento"))
            elif self._vazia_desde is not None and agora - self._vazia_desde >= FILA_VAZIA_S:
                ociosos = [aid for aid in saiveis if self.humor[aid].ocioso_s >= OCIOSO_PARA_SAIR_S]
                if ociosos:
                    aid = max(ociosos, key=lambda x: self.humor[x].ocioso_s)
                    decisoes.append(Decisao("demissao", aid, motivo="sem trabalho"))
            if decisoes:
                self._ultima_demissao = agora
                return decisoes

        # 2) contratação quando a fila não para de crescer
        if (self._alta_desde is not None and agora - self._alta_desde >= SEGURAR_ALTA_S
                and agora - self._ultima_contratacao >= INTERVALO_CONTRATACAO_S
                and mesas_livres > 0 and len(presentes) < self.max_equipe):
            vaga = self._vaga_em_falta(presentes)
            if vaga is not None:
                self._ultima_contratacao = agora
                self._alta_desde = agora
                return [Decisao("contratacao", vaga=vaga, motivo="fila de trabalho alta")]

        # 3) discussão entre perfis que batem de frente (ou entre dois exaustos)
        if agora - self._ultima_discussao >= INTERVALO_DISCUSSAO_S:
            livres = [str(a.get("id")) for a in agentes
                      if not a.get("paused") and a.get("status") in ("TRABALHANDO", "PARADO")
                      and str(a.get("id")) in self.humor and str(a.get("id")) != "diretor"]
            candidatos: list[tuple[float, str, str]] = []
            for i, a in enumerate(livres):
                for b in livres[i + 1:]:
                    pa, pb = perfil_de(a, self.vagas_por_agente)[0], perfil_de(b, self.vagas_por_agente)[0]
                    soma = self.humor[a].estresse + self.humor[b].estresse
                    if (pb in PERFIS[pa]["conflita"] and soma >= 110) or soma >= 150:
                        candidatos.append((soma, a, b))
            if candidatos and self.rng.random() < 0.6:
                candidatos.sort(reverse=True)
                _, a, b = candidatos[min(len(candidatos) - 1, self.rng.randrange(min(3, len(candidatos))))]
                briga = self.humor[a].estresse >= 75 and self.humor[b].estresse >= 75
                pa, pb = perfil_de(a, self.vagas_por_agente)[0], perfil_de(b, self.vagas_por_agente)[0]
                self._ultima_discussao = agora
                for aid in (a, b):
                    self.humor[aid].estresse = min(100.0, self.humor[aid].estresse + (15 if briga else 8))
                    self.humor[aid].satisfacao = max(0.0, self.humor[aid].satisfacao - (10 if briga else 5))
                return [Decisao("discussao", a, b, briga=briga, falas=falas_discussao(a, b, pa, pb, briga))]
        return decisoes

    # ------------------------------------------------------------ registro

    def registrar(self, tipo: str, texto: str, agente: str = "") -> dict[str, Any]:
        evento = {"tipo": tipo, "texto": texto, "agente": agente, "hora": datetime.now().strftime("%H:%M")}
        self.eventos.appendleft(evento)
        return evento

    def entrou(self, aid: str, vaga_id: str | None = None) -> None:
        self.humor[aid] = Humor(estresse=15.0, satisfacao=85.0)
        if vaga_id:
            self.vagas_por_agente[aid] = vaga_id

    def saiu(self, aid: str) -> None:
        self.humor.pop(aid, None)
        self.vagas_por_agente.pop(aid, None)

    def resumo(self, equipe: int, mesas_livres: int) -> dict[str, Any]:
        estresse = [h.estresse for h in self.humor.values()]
        media = sum(estresse) / len(estresse) if estresse else 0.0
        clima = "tranquilo" if media < 45 else "puxado" if media < 70 else "no limite"
        return {
            "automatico": self.automatico,
            "fila": round(self.fila, 1),
            "minutos_de_fila": round(self.minutos_de_fila(), 1),
            "equipe": equipe,
            "max": self.max_equipe,
            "mesas_livres": mesas_livres,
            "clima": clima,
            "estresse_medio": round(media),
            "humor": {aid: {**h.to_dict(), "perfil": perfil_de(aid, self.vagas_por_agente)[0],
                            "area": perfil_de(aid, self.vagas_por_agente)[1],
                            "origem": POR_ID[self.vagas_por_agente[aid]].origem
                            if self.vagas_por_agente.get(aid) in POR_ID else None}
                      for aid, h in self.humor.items()},
            "eventos": list(self.eventos)[:6],
        }


USO_RH = ("Comandos de RH: /rh (situação da equipe) · /rh auto · /rh manual · "
          "/contratar [área ou cargo] · /demitir <nome>")


def interpretar_comando_rh(texto: str) -> tuple[str, Any] | str | None:
    """``/rh``, ``/contratar``, ``/demitir``. Devolve (comando, payload), um texto de uso, ou None se não é RH."""
    partes = texto.strip().split(maxsplit=1)
    if not partes:
        return None
    cmd, resto = partes[0].lower(), (partes[1].strip() if len(partes) > 1 else "")
    if cmd == "/rh":
        if not resto:
            return ("rh_status", None)
        if resto.lower() in ("auto", "automatico", "automático", "ligar"):
            return ("rh_auto", True)
        if resto.lower() in ("manual", "desligar"):
            return ("rh_auto", False)
        return USO_RH
    if cmd == "/contratar":
        return ("rh_contratar", resto or None)
    if cmd == "/demitir":
        return ("rh_demitir", resto) if resto else "Diga quem: /demitir <nome>. " + USO_RH
    return None
