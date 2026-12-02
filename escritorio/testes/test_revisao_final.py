"""ETAPA 6 — casos da revisão final: cada teste reproduz um problema antes de a correção existir."""

from __future__ import annotations

import time
from datetime import date
from pathlib import Path

import httpx
import pytest

from escritorio.config.settings import Settings
from escritorio.ia.nsi_fetcher import FetcherSeguro, UrlInvalida
from escritorio.servicos.configuracoes import ARQ_RADAR, editar_yaml
from escritorio.testes.apoio_ui import montar_servicos

FIXTURES = Path(__file__).parent / "fixtures" / "radar"
DADOS_DO_CONSUMIDOR = ("Maria Souza", "maria.souza@email.com", "98765-4321", "123.456.789-09", "João P.")
IP_PUBLICO = "93.184.216.34"


# ------------------------------------------------------------------ endereço interno

def _fetcher(handler) -> FetcherSeguro:  # type: ignore[no-untyped-def]
    return FetcherSeguro(transporte=httpx.MockTransport(handler), resolver=lambda host: [IP_PUBLICO])


def test_redirecionamento_relativo_fica_no_mesmo_host_publico() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/":
            return httpx.Response(302, headers={"Location": "/pagina"})
        assert request.url.host == "oferta.test"
        return httpx.Response(200, text="<html>ok</html>")

    pagina = _fetcher(handler).buscar("https://oferta.test/")
    assert pagina.url_final == "https://oferta.test/pagina"


@pytest.mark.parametrize("destino", ["//127.0.0.1/admin", "//[::1]/", "//169.254.169.254/latest/meta-data"])
def test_redirecionamento_sem_esquema_para_interno_e_recusado(destino: str) -> None:
    fetcher = _fetcher(lambda r: httpx.Response(302, headers={"Location": destino}))
    with pytest.raises(UrlInvalida):
        fetcher.buscar("https://oferta.test/")


@pytest.mark.parametrize("url", ["http://[::1]/", "http://[::ffff:127.0.0.1]/", "http://2130706433/",
                                 "http://0x7f000001/", "http://localhost/", "http://127.1/"])
def test_formas_alternativas_de_endereco_interno_sao_recusadas(url: str) -> None:
    with pytest.raises(UrlInvalida):
        FetcherSeguro(transporte=httpx.MockTransport(lambda r: httpx.Response(200))).buscar(url)


# ------------------------------------------------------------------ Radar

def _servicos_radar(tmp_path: Path, settings: Settings, *, intervalo: float):  # type: ignore[no-untyped-def]
    servicos = montar_servicos(tmp_path, settings)
    radar = servicos.radar
    texto = radar.caminho_config.read_text(encoding="utf-8")
    for caminho, valor in ((("coleta", "automatica"), True), (("coleta", "intervalo_s"), intervalo),
                           (("plataforma_hotmart", "ativo"), True), (("plataforma_hotmart", "modo"), "automatico")):
        texto = editar_yaml(texto, caminho, valor)
    (radar.caminho_config.parent / ARQ_RADAR).write_text(texto, encoding="utf-8")
    radar._hoje = lambda: date(2026, 12, 2)
    return servicos


def test_fechar_o_app_no_meio_da_espera_do_radar_encerra_a_thread(tmp_path: Path, temp_settings: Settings) -> None:
    servicos = _servicos_radar(tmp_path, temp_settings, intervalo=30.0)
    paginas = {"/robots.txt": "User-agent: *\nDisallow: /busca/\n",
               "/empresa/hotmart/": (FIXTURES / "empresa_hotmart.html").read_text(encoding="utf-8")}
    servicos.radar._fabrica_fetcher = lambda c: _fetcher(
        lambda r: httpx.Response(200, text=paginas.get(r.url.path, (FIXTURES / "lista_hotmart.html")
                                                       .read_text(encoding="utf-8"))))
    assert servicos.radar.atualizar_agora() is None
    time.sleep(0.3)  # já leu robots.txt e a página da empresa: está esperando os 30 s do ritmo
    inicio = time.monotonic()
    assert servicos.encerrar() is True
    assert time.monotonic() - inicio < 2.0


def test_radar_nao_grava_dado_pessoal_em_nenhum_arquivo(tmp_path: Path, temp_settings: Settings) -> None:
    servicos = montar_servicos(tmp_path, temp_settings)
    radar = servicos.radar
    radar._hoje = lambda: date(2026, 12, 2)
    radar.pasta_importar.mkdir(parents=True, exist_ok=True)
    (radar.pasta_importar / "hotmart.html").write_text((FIXTURES / "lista_hotmart.html").read_text(encoding="utf-8"),
                                                        encoding="utf-8")
    assert radar.importar_paginas() is None
    fim = time.monotonic() + 10
    while radar.estado.fase == "carregando" and time.monotonic() < fim:
        for evento in servicos.executor.drenar():
            radar.ao_evento(evento)
        time.sleep(0.01)
    assert radar.lidas(3) > 0
    gravados = [p for p in (*radar.pasta_dados.glob("*.json"), *radar.reports_dir.rglob("*.*"),
                            *radar.pasta_dados.glob("*.txt")) if "importadas" not in p.parts]
    assert gravados
    for arquivo in gravados:
        texto = arquivo.read_text(encoding="utf-8")
        assert not any(dado in texto for dado in DADOS_DO_CONSUMIDOR), arquivo
    servicos.encerrar()


def test_cancelar_importacao_nao_deixa_estado_preso(tmp_path: Path, temp_settings: Settings) -> None:
    servicos = montar_servicos(tmp_path, temp_settings)
    radar = servicos.radar
    radar.pasta_importar.mkdir(parents=True, exist_ok=True)
    for n in range(30):
        (radar.pasta_importar / f"hotmart_{n}.html").write_text(
            (FIXTURES / "lista_hotmart.html").read_text(encoding="utf-8"), encoding="utf-8")
    radar.importar_paginas()
    radar.cancelar()
    fim = time.monotonic() + 10
    while (radar.rodando or radar.estado.fase == "carregando") and time.monotonic() < fim:
        for evento in servicos.executor.drenar():
            radar.ao_evento(evento)
        time.sleep(0.01)
    assert radar.estado.fase != "carregando" and not radar.rodando
    assert radar.importar_paginas() is None or not radar.rodando  # dá para começar de novo
    servicos.encerrar()


# ------------------------------------------------------------------ rótulos no escritório

def test_rotulo_de_um_agente_nao_cobre_o_corpo_de_outro() -> None:
    import pygame

    from escritorio.orquestrador.agents import AGENT_DEFINITIONS
    from escritorio.ui.scene import area_corpo, posicionar_rotulos
    from escritorio.ui.vida import VidaEscritorio

    pygame.init()
    vida = VidaEscritorio()
    dados = [{**a, "status": "TRABALHANDO"} for a in AGENT_DEFINITIONS]
    vida.sincronizar(dados)
    pontos = []
    for ator in vida.atores.values():
        alvo = vida.destino_por_status(ator)
        ator.x, ator.y = float(alvo[0]), float(alvo[1])
        x, y = ator.pos_desenho()
        pontos.append({**next(d for d in dados if d["id"] == ator.id), "x": x, "y": y})
    rotulos = posicionar_rotulos(pontos)
    for dono, rect in rotulos.items():
        for outro in pontos:
            if outro["id"] != dono:
                assert not rect.colliderect(area_corpo(outro["x"], outro["y"])), (dono, outro["id"])
