"""Apoio aos testes de interface sem tela: monta o app real com serviços locais.

Nada aqui acessa a rede: o pipeline NSI é trocado por um falso que emite os
mesmos eventos de progresso, e o orquestrador fica desligado.
"""

from __future__ import annotations

import os
import queue
import shutil
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame  # noqa: E402

from escritorio.config.settings import Settings  # noqa: E402
from escritorio.ia.nsi_comando import ComandoNSI  # noqa: E402
from escritorio.orquestrador.nsi_pipeline import (  # noqa: E402
    ETAPAS_NIVEL_3,
    STATUS_OK,
    STATUS_PENDENTE,
    STATUS_RODANDO,
    EventoProgresso,
    ResultadoPipeline,
)
from escritorio.servicos.container import Servicos, criar_servicos  # noqa: E402
from escritorio.ui.aplicacao import Aplicacao  # noqa: E402

RAIZ = Path(__file__).resolve().parents[2]
CONFIGS = ("estimativas.yaml", "fontes_ofertas.yaml")
DT = 1 / 60
RESOLUCOES = ((1280, 720), (1600, 900), (1920, 1080))


class PipelineFalso:
    """Emite pendente/rodando/ok de cada etapa; ``montar`` decide o resultado."""

    def __init__(self, fila: queue.Queue[EventoProgresso], montar: Callable[[ComandoNSI], ResultadoPipeline],
                 atraso: float = 0.0, liberar: threading.Event | None = None) -> None:
        self.fila = fila
        self.montar = montar
        self.atraso = atraso
        self.liberar = liberar
        self.cancelamento = threading.Event()

    def executar(self, comando: ComandoNSI) -> ResultadoPipeline:
        for etapa in ETAPAS_NIVEL_3:
            self.fila.put(EventoProgresso(etapa, STATUS_PENDENTE))
        resultado = self.montar(comando)
        for etapa in ETAPAS_NIVEL_3:
            if self.cancelamento.is_set():
                resultado.cancelado = True
                return resultado
            self.fila.put(EventoProgresso(etapa, STATUS_RODANDO, "trabalhando"))
            if self.liberar is not None:
                self.liberar.wait(5)
            time.sleep(self.atraso)
            self.fila.put(EventoProgresso(etapa, STATUS_OK, "pronto"))
        return resultado


def resultado_vazio(comando: ComandoNSI) -> ResultadoPipeline:
    return ResultadoPipeline(comando=comando)


def copiar_configs(destino: Path) -> Path:
    destino.mkdir(parents=True, exist_ok=True)
    for nome in CONFIGS:
        shutil.copy(RAIZ / "config" / nome, destino / nome)
    return destino


def montar_servicos(tmp_path: Path, settings: Settings,
                    montar: Callable[[ComandoNSI], ResultadoPipeline] = resultado_vazio,
                    **pipeline: Any) -> Servicos:
    servicos = criar_servicos(settings, com_orquestrador=False, pasta_config=copiar_configs(tmp_path / "config"))
    servicos.nsi.caminho_inbox = tmp_path / "ofertas_inbox.txt"
    servicos.nsi.inbox = []
    servicos.nsi.fabrica_pipeline = lambda fila: PipelineFalso(fila, montar, **pipeline)
    servicos.nsi.abrir_link = lambda url: None  # teste nunca abre navegador
    if servicos.radar is not None:
        servicos.radar.abrir_link = lambda url: None
    return servicos


class AreaTransferencia:
    def __init__(self, texto: str = "") -> None:
        self.texto = texto

    def copiar(self, texto: str) -> bool:
        self.texto = texto
        return True

    def colar(self) -> str:
        return self.texto


def montar_app(tmp_path: Path, settings: Settings, *, tamanho: tuple[int, int] = RESOLUCOES[0],
               servicos: Servicos | None = None, area: AreaTransferencia | None = None) -> Aplicacao:
    area = area or AreaTransferencia()
    app = Aplicacao(servicos or montar_servicos(tmp_path, settings), caminho_prefs=tmp_path / "ui_prefs.json",
                    caminho_log=tmp_path / "app.log", copiar=area.copiar, colar=area.colar)
    app.abrir(tamanho)
    frames(app, 2)
    return app


def frames(app: Aplicacao, n: int = 1, eventos: list[pygame.event.Event] | None = None) -> None:
    for i in range(n):
        app.passo(eventos if (eventos and i == 0) else [], DT)


def clicar_em(app: Aplicacao, pos: tuple[int, int]) -> None:
    app.passo([pygame.event.Event(pygame.MOUSEMOTION, pos=pos, rel=(0, 0), buttons=(0, 0, 0))], DT)
    app.passo([pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=pos, button=1),
               pygame.event.Event(pygame.MOUSEBUTTONUP, pos=pos, button=1)], DT)


def controle(app: Aplicacao, rotulo: str) -> Any:
    item = app.quadro_sobre.achar(rotulo) or app.quadro.achar(rotulo)
    assert item is not None, f"controle {rotulo!r} não está na tela"
    return item


def clicar(app: Aplicacao, rotulo: str) -> None:
    item = controle(app, rotulo)
    assert item.habilitado, f"controle {rotulo!r} está desabilitado"
    clicar_em(app, item.rect.center)


def tecla(app: Aplicacao, key: int, mod: int = 0) -> None:
    app.passo([pygame.event.Event(pygame.KEYDOWN, key=key, mod=mod, unicode="", scancode=0)], DT)


def digitar(app: Aplicacao, texto: str) -> None:
    app.passo([pygame.event.Event(pygame.TEXTINPUT, text=texto)], DT)


def esperar(app: Aplicacao, condicao: Callable[[], bool], timeout: float = 5.0) -> None:
    fim = time.monotonic() + timeout
    while time.monotonic() < fim:
        frames(app)
        if condicao():
            return
        time.sleep(0.01)
    raise AssertionError("condição não aconteceu a tempo")


def erros_no_log(app: Aplicacao) -> list[str]:
    caminho = app.erros.caminho_log
    if not caminho.exists():
        return []
    return [linha for linha in caminho.read_text(encoding="utf-8").splitlines() if " ERROR " in linha]
