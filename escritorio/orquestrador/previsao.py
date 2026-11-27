"""Previsão honesta de quando sai a próxima oferta analisada.

O pipeline tem etapas medidas de verdade:
    coleta → filtragem → validação/compliance → score → análise da IA → oferta pronta

Cada etapa estima seu tempo pela média móvel das últimas 10 execuções reais
(tabela ``DuracaoEtapa``). Sem histórico, usa ``previsao_padrao_s`` do settings;
para a análise da IA, usa a latência média do provedor ativo quando existir.

Este módulo é puro: não faz rede, não abre banco. O orquestrador mede, grava
e chama ``RodadaPipeline`` / ``montar_contador``.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

ETAPAS: list[tuple[str, str]] = [
    ("coleta", "Coleta"),
    ("filtragem", "Filtragem"),
    ("validacao", "Validação"),
    ("score", "Score"),
    ("analise_ia", "Análise IA"),
]
NOMES_ETAPA = dict(ETAPAS)
PREVISAO_PADRAO_S: dict[str, float] = {
    "coleta": 5.0,
    "filtragem": 1.0,
    "validacao": 2.0,
    "score": 1.0,
    "analise_ia": 20.0,
}
JANELA_MEDIA = 10
FOLGA_ATRASO_S = 3.0  # abaixo disso não chamamos de "atrasada" (ruído de medição)


def media_movel(duracoes: list[float], janela: int = JANELA_MEDIA) -> float | None:
    """Média das últimas ``janela`` durações (a lista vem da mais antiga para a mais nova)."""
    validas = [d for d in duracoes if d >= 0][-janela:]
    if not validas:
        return None
    return sum(validas) / len(validas)


def estimar_etapa(etapa: str, historico: list[float], padrao: dict[str, float] | None = None,
                  *, latencia_ia_ms: float = 0.0) -> tuple[float, str]:
    """(segundos estimados, origem). Origem: "histórico", "latência da IA" ou "padrão"."""
    media = media_movel(historico)
    if media is not None:
        return media, "histórico"
    if etapa == "analise_ia" and latencia_ia_ms > 0:
        return latencia_ia_ms / 1000.0, "latência da IA"
    tabela = {**PREVISAO_PADRAO_S, **(padrao or {})}
    return float(tabela.get(etapa, 1.0)), "padrão"


def estimar_rodada(historicos: dict[str, list[float]], padrao: dict[str, float] | None = None,
                   *, latencia_ia_ms: float = 0.0) -> dict[str, float]:
    return {
        etapa: estimar_etapa(etapa, historicos.get(etapa, []), padrao, latencia_ia_ms=latencia_ia_ms)[0]
        for etapa, _ in ETAPAS
    }


def mmss(segundos: float) -> str:
    s = max(0, int(round(segundos)))
    if s >= 3600:
        return f"{s // 3600}:{(s % 3600) // 60:02d}:{s % 60:02d}"
    return f"{s // 60:02d}:{s % 60:02d}"


@dataclass
class Etapa:
    id: str
    estimado_s: float
    estado: str = "pendente"  # pendente | andamento | feita | pulada | erro
    inicio: float | None = None
    fim: float | None = None
    motivo: str = ""

    def duracao(self, agora: float) -> float:
        if self.inicio is None:
            return 0.0
        return (self.fim if self.fim is not None else agora) - self.inicio


@dataclass
class RodadaPipeline:
    """Uma rodada do pipeline: o que já foi feito, o que está andando e o que falta."""

    estimativas: dict[str, float]
    numero: int = 1
    inicio: float = field(default_factory=time.time)
    etapas: list[Etapa] = field(default_factory=list)
    concluida: bool = False

    def __post_init__(self) -> None:
        if not self.etapas:
            self.etapas = [Etapa(eid, float(self.estimativas.get(eid, 1.0))) for eid, _ in ETAPAS]

    def etapa(self, eid: str) -> Etapa:
        return next(e for e in self.etapas if e.id == eid)

    def iniciar(self, eid: str, agora: float | None = None) -> None:
        e = self.etapa(eid)
        e.estado, e.inicio, e.fim, e.motivo = "andamento", agora if agora is not None else time.time(), None, ""

    def motivo(self, eid: str, texto: str) -> None:
        """Explica um atraso enquanto a etapa ainda anda (ex.: '429, nova tentativa em 30 s')."""
        self.etapa(eid).motivo = texto

    def concluir(self, eid: str, agora: float | None = None, *, estado: str = "feita", motivo: str = "") -> float:
        e = self.etapa(eid)
        e.fim = agora if agora is not None else time.time()
        if e.inicio is None:
            e.inicio = e.fim
        # Motivo de espera ("aguardando X responder") some quando a etapa dá certo.
        e.estado, e.motivo = estado, motivo or ("" if estado == "feita" else e.motivo)
        return e.duracao(e.fim)

    def atual(self) -> Etapa | None:
        return next((e for e in self.etapas if e.estado == "andamento"), None)

    def restante_s(self, agora: float) -> float:
        """Quanto falta, pelas estimativas. Etapa atrasada conta 0 (o atraso aparece à parte)."""
        total = 0.0
        for e in self.etapas:
            if e.estado == "andamento":
                total += max(0.0, e.estimado_s - e.duracao(agora))
            elif e.estado == "pendente":
                total += e.estimado_s
        return total

    def atraso_s(self, agora: float) -> float:
        e = self.atual()
        if e is None:
            return 0.0
        excesso = e.duracao(agora) - e.estimado_s
        return excesso if excesso > FOLGA_ATRASO_S else 0.0

    def linha_do_tempo(self, agora: float) -> list[dict[str, Any]]:
        saida = []
        for e in self.etapas:
            item: dict[str, Any] = {"id": e.id, "nome": NOMES_ETAPA.get(e.id, e.id), "estado": e.estado,
                                    "motivo": e.motivo}
            if e.estado in ("feita", "pulada", "erro"):
                item["texto"] = mmss(e.duracao(agora))
            elif e.estado == "andamento":
                falta = e.estimado_s - e.duracao(agora)
                item["texto"] = (f"{mmss(falta)} restante" if falta >= -FOLGA_ATRASO_S
                                 else f"atrasada +{mmss(-falta)}")
            else:
                item["texto"] = f"~{mmss(e.estimado_s)}"
            saida.append(item)
        return saida


def montar_contador(
    rodada: RodadaPipeline | None,
    *,
    agora: float,
    primeira_pronta: bool,
    pausado: bool,
    proxima_rodada_em: float | None,
    aviso_fonte: str | None,
) -> dict[str, Any]:
    """Dados do contador do topo. ``fim_ts`` é um horário absoluto (a UI conta sozinha entre snapshots).

    - rodada em andamento → fim_ts = agora + restante estimado;
    - entre rodadas → fim_ts = início da próxima rodada + soma das estimativas.
    """
    rotulo = "1ª oferta em" if not primeira_pronta else "Próxima oferta em"
    base: dict[str, Any] = {"rotulo": rotulo, "aviso_fonte": aviso_fonte, "pausado": pausado,
                            "primeira_pronta": primeira_pronta, "etapas": [], "atraso_s": 0.0, "motivo": ""}
    if pausado:
        return {**base, "estado": "pausado", "fim_ts": None}
    if rodada is not None and not rodada.concluida:
        atual = rodada.atual()
        return {
            **base,
            "estado": "andamento",
            "fim_ts": agora + rodada.restante_s(agora),
            "etapas": rodada.linha_do_tempo(agora),
            "atraso_s": rodada.atraso_s(agora),
            "motivo": atual.motivo if atual is not None else "",
        }
    if proxima_rodada_em is not None:
        soma = sum(rodada.estimativas.values()) if rodada is not None else 0.0
        etapas = rodada.linha_do_tempo(agora) if rodada is not None else []
        return {**base, "estado": "aguardando", "fim_ts": proxima_rodada_em + soma, "etapas": etapas}
    return {**base, "estado": "iniciando", "fim_ts": None}
