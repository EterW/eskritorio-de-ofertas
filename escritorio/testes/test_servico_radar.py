"""Serviço do Radar: coleta em thread, bloqueio → assistido, importação, agenda, plataformas e distribuição."""

from __future__ import annotations

import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from escritorio.ia.nsi_fetcher import FetcherSeguro
from escritorio.orquestrador.radar_coletor import MODO_ASSISTIDO
from escritorio.orquestrador.radar_distribuicao import DEST_ANALISE, DEST_DIRETOR
from escritorio.servicos.configuracoes import ARQ_RADAR, MODELOS, editar_yaml
from escritorio.servicos.radar import ServicoRadar
from escritorio.ui.trabalhos import Executor

FIXTURES = Path(__file__).parent / "fixtures" / "radar"
HOJE = date(2026, 12, 2)
ROBOTS = "User-agent: *\nDisallow: /busca/\n"


def _config(pasta: Path, automatica: bool = True) -> None:
    texto = MODELOS[ARQ_RADAR]()
    texto = editar_yaml(texto, ("coleta", "automatica"), automatica)
    texto = editar_yaml(texto, ("coleta", "intervalo_s"), 0.0)
    texto = editar_yaml(texto, ("plataforma_hotmart", "ativo"), True)
    texto = editar_yaml(texto, ("plataforma_hotmart", "modo"), "automatico")
    texto = editar_yaml(texto, ("plataforma_hotmart", "motivo"), "")
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / ARQ_RADAR).write_text(texto, encoding="utf-8")


def _fetcher(paginas: dict[str, tuple[int, str]], pedidos: list[str]) -> FetcherSeguro:
    def handler(request: httpx.Request) -> httpx.Response:
        caminho = request.url.raw_path.decode()
        pedidos.append(caminho)
        status, corpo = {"/robots.txt": (200, ROBOTS), **paginas}.get(caminho, (404, ""))
        return httpx.Response(status, text=corpo)

    return FetcherSeguro(transporte=httpx.MockTransport(handler), resolver=lambda host: ["104.18.0.1"])


def _servico(tmp_path: Path, paginas: dict[str, tuple[int, str]] | None = None, automatica: bool = True,
             agora: datetime | None = None) -> tuple[ServicoRadar, dict[str, list], list[str]]:
    _config(tmp_path / "config", automatica)
    recebidos: dict[str, list] = {}
    pedidos: list[str] = []
    destinos = {d: (lambda p, d=d: recebidos.setdefault(d, []).append(p)) for d in (DEST_ANALISE, DEST_DIRETOR)}
    servico = ServicoRadar(Executor(), pasta_config=tmp_path / "config", pasta_dados=tmp_path / "dados",
                           reports_dir=tmp_path / "relatorios", destinos=destinos,
                           fabrica_fetcher=lambda c: _fetcher(paginas or {}, pedidos), hoje=lambda: HOJE,
                           agora=lambda: agora or datetime(2026, 12, 2, 9, 0), abrir_link=lambda u: None)
    return servico, recebidos, pedidos


def _esperar(servico: ServicoRadar) -> list[Any]:
    notas = []
    fim = time.monotonic() + 10
    while time.monotonic() < fim:
        for evento in servico.executor.drenar():
            if (nota := servico.ao_evento(evento)) is not None:
                notas.append(nota)
        if not servico.rodando and servico.estado.fase != "carregando":
            return notas
        time.sleep(0.01)
    raise AssertionError("o Radar não terminou")


def _html(nome: str) -> str:
    return (FIXTURES / nome).read_text(encoding="utf-8")


PAGINAS_OK = {"/empresa/hotmart/": (200, _html("empresa_hotmart.html")),
              "/empresa/hotmart/lista-reclamacoes/": (200, _html("lista_hotmart.html"))}


def test_coleta_automatica_completa(tmp_path: Path) -> None:
    servico, recebidos, pedidos = _servico(tmp_path, PAGINAS_OK)
    assert servico.atualizar_agora() is None
    assert servico.agente_ativo() == "radar"
    notas = _esperar(servico)
    assert notas and notas[-1].tom == "sucesso"
    assert servico.lidas(3) == 3
    assert any(i.produto == "Método Turbo" for i in servico.ranking())
    assert next(p for p in servico.plataformas() if p.chave == "hotmart").confirmado
    assert (tmp_path / "relatorios" / "radar" / "2026-12-02.md").exists()
    assert DEST_DIRETOR in recebidos
    assert not any(p.startswith("/busca") for p in pedidos)


def test_bloqueio_vira_modo_assistido_e_avisa(tmp_path: Path) -> None:
    servico, _, pedidos = _servico(tmp_path, {"/empresa/hotmart/": (403, _html("bloqueado.html"))})
    servico.atualizar_agora()
    notas = _esperar(servico)
    hotmart = next(p for p in servico.plataformas() if p.chave == "hotmart")
    assert hotmart.modo == MODO_ASSISTIDO and "bloqueio" in hotmart.motivo
    assert notas[-1].tom == "alerta" and "assistido" in notas[-1].texto
    assert pedidos.count("/empresa/hotmart/") == 1
    assert "assistido" in servico.aviso_modo().lower() or "Hotmart" in servico.aviso_modo()
    relatorio = (tmp_path / "relatorios" / "radar" / "2026-12-02.md").read_text(encoding="utf-8")
    assert "## Limitações" in relatorio and "bloqueio" in relatorio


def test_automatica_desligada_explica_e_nao_usa_rede(tmp_path: Path) -> None:
    servico, _, pedidos = _servico(tmp_path, PAGINAS_OK, automatica=False)
    aviso = servico.atualizar_agora()
    assert aviso and "Importar página salva" in aviso
    assert pedidos == [] and not servico.rodando


def test_importar_pagina_salva(tmp_path: Path) -> None:
    servico, _, pedidos = _servico(tmp_path, automatica=False)
    assert "Nenhuma página salva" in (servico.importar_paginas() or "")
    (servico.pasta_importar / "kiwify.html").write_text(_html("pagina_salva_kiwify.html"), encoding="utf-8")
    (servico.pasta_importar / "verificacao.html").write_text(_html("bloqueado.html"), encoding="utf-8")
    assert servico.importar_paginas() is None
    notas = _esperar(servico)
    assert servico.lidas(3) == 2 and pedidos == []
    kiwify = next(p for p in servico.plataformas() if p.chave == "kiwify")
    assert kiwify.confirmado and kiwify.ativo
    assert (servico.pasta_importar / "importadas" / "kiwify.html").exists()
    assert "verificação" in notas[-1].detalhes


def test_agenda_roda_uma_vez_por_dia_e_respeita_pausa(tmp_path: Path) -> None:
    servico, _, _ = _servico(tmp_path, PAGINAS_OK, agora=datetime(2026, 12, 2, 7, 0))
    servico.tique()
    assert not servico.rodando  # antes das 08:00
    servico._agora = lambda: datetime(2026, 12, 2, 8, 1)
    servico.pausar()
    servico.tique()
    assert not servico.rodando
    servico.retomar()
    servico.tique()
    assert servico.rodando
    _esperar(servico)
    servico.tique()
    assert not servico.rodando  # já rodou hoje


def test_adicionar_remover_plataforma_preserva_comentarios(tmp_path: Path) -> None:
    servico, _, _ = _servico(tmp_path)
    assert "Slug inválido" in (servico.adicionar_plataforma("Nova", "Nova Plataforma!") or "")
    assert servico.adicionar_plataforma("Nova", "nova-plataforma") is None
    assert servico.adicionar_plataforma("Nova", "nova-plataforma") == "Essa plataforma já está cadastrada."
    nova = next(p for p in servico.plataformas() if p.slug == "nova-plataforma")
    assert not nova.ativo and nova.modo == MODO_ASSISTIDO
    servico.remover_plataforma(nova.chave)
    assert all(p.slug != "nova-plataforma" for p in servico.plataformas())
    texto = servico.caminho_config.read_text(encoding="utf-8")
    assert "# Radar de Reclamações" in texto and "plataforma_hotmart:" in texto


def test_ignorar_some_do_ranking_e_da_distribuicao(tmp_path: Path) -> None:
    servico, _, _ = _servico(tmp_path, PAGINAS_OK)
    servico.atualizar_agora()
    _esperar(servico)
    servico.ignorar("Método Turbo")
    assert all(i.produto != "Método Turbo" for i in servico.ranking())
    assert servico.item("Método Turbo") is not None  # o painel ainda abre (para desfazer)
    recarregado, _, _ = _servico(tmp_path, PAGINAS_OK)
    assert "Método Turbo" in recarregado.ignorados


@pytest.mark.parametrize("periodo", [3, 7, 30])
def test_filtros_de_periodo_e_ordem(tmp_path: Path, periodo: int) -> None:
    servico, _, _ = _servico(tmp_path, PAGINAS_OK)
    servico.atualizar_agora()
    _esperar(servico)
    itens = servico.ranking(periodo=periodo, ordem="produto")
    assert [i.produto for i in itens] == sorted((i.produto for i in itens), key=str.lower)
    assert servico.ranking(periodo=periodo, busca="turbo")[0].produto == "Método Turbo"
