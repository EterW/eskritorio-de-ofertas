"""Serviço da Análise de Ofertas: validação inline, link no meio do texto, fila, falhas e cartões."""

from __future__ import annotations

import queue
import threading
import time
from pathlib import Path

import httpx
import pytest

from escritorio.ia.nsi_fetcher import FetcherSeguro
from escritorio.orquestrador.nsi_pipeline import PipelineNSI
from escritorio.servicos.nsi import (
    FASE_CANCELADO,
    FASE_ERRO,
    FASE_SUCESSO,
    Notificacao,
    ServicoNSI,
    extrair_link,
    validar_url,
)
from escritorio.testes.test_nsi_pipeline import HTML_OFERTA
from escritorio.ui.trabalhos import Executor

IP_PUBLICO = "93.184.216.34"


@pytest.mark.parametrize(("texto", "trecho"), [
    ("", "Cole o link"),
    ("   ", "Cole o link"),
    ("exemplo.com/oferta", "começar com http"),
    ("olá, tudo bem?", "não parece um link"),
    ("http://127.0.0.1/admin", "bloqueada"),
    ("http://192.168.0.10/", "bloqueada"),
    ("ftp://arquivos.test/x", "http"),
])
def test_validacao_inline(texto: str, trecho: str) -> None:
    erro = validar_url(texto)
    assert erro is not None and trecho in erro, erro


@pytest.mark.parametrize("texto", [
    "https://oferta.test/curso",
    "olha essa: https://oferta.test/curso?utm_source=fb, achei no feed",
])
def test_link_valido_ate_no_meio_do_texto(texto: str) -> None:
    assert validar_url(texto) is None
    assert extrair_link(texto).startswith("https://oferta.test/curso")


def _fetcher(html: str = HTML_OFERTA, status: int = 200, atraso: float = 0.0) -> FetcherSeguro:
    def handler(request: httpx.Request) -> httpx.Response:
        time.sleep(atraso)
        return httpx.Response(status, text=html)

    return FetcherSeguro(transporte=httpx.MockTransport(handler), resolver=lambda host: [IP_PUBLICO])


def _servico(tmp_path: Path, fabrica=None) -> ServicoNSI:
    fabrica = fabrica or (lambda fila: PipelineNSI(fetcher=_fetcher(), fila=fila))
    return ServicoNSI(Executor(), tmp_path / "relatorios", fabrica, caminho_inbox=tmp_path / "inbox.txt")


def _drenar_ate_fim(servico: ServicoNSI, timeout: float = 10.0) -> list[Notificacao]:
    notas: list[Notificacao] = []
    fim = time.monotonic() + timeout
    while time.monotonic() < fim:
        for evento in servico.executor.drenar():
            nota = servico.ao_evento(evento)
            if nota is not None:
                notas.append(nota)
        if not servico.rodando and servico.estado.fase not in ("carregando",):
            for evento in servico.executor.drenar():
                nota = servico.ao_evento(evento)
                if nota is not None:
                    notas.append(nota)
            return notas
        time.sleep(0.01)
    raise AssertionError("a análise não terminou")


def test_analise_completa_com_observacoes_do_dono(tmp_path: Path) -> None:
    servico = _servico(tmp_path)
    assert servico.iniciar("veja https://oferta.test/curso", 3, observacoes="vi 40 anúncios ativos") is None
    notas = _drenar_ate_fim(servico)
    assert servico.estado.fase == FASE_SUCESSO
    assert any(n.tom == "sucesso" for n in notas)
    cartoes = {c.titulo: c for c in servico.cartoes()}
    sinais = cartoes["Sinais de escala"].linhas
    assert any("40" in linha.rotulo and linha.etiqueta == "informado" for linha in sinais)
    assert servico.estado.relatorio is not None and servico.estado.relatorio.caminho_md.exists()


def test_todo_numero_dos_cartoes_tem_etiqueta(tmp_path: Path) -> None:
    servico = _servico(tmp_path)
    servico.iniciar("https://oferta.test/curso", 3)
    _drenar_ate_fim(servico)
    for cartao in servico.cartoes():
        for linha in cartao.linhas:
            if any(ch.isdigit() for ch in linha.valor) and cartao.titulo not in ("Fontes e limitações", "Riscos",
                                                                                 "Como replicar", "Veredito"):
                assert linha.etiqueta, (cartao.titulo, linha)


def test_pagina_sem_preco_mostra_indisponivel_com_motivo(tmp_path: Path) -> None:
    html = "<html><head><title>Mentoria</title></head><body>lista de espera</body></html>"
    servico = _servico(tmp_path, lambda fila: PipelineNSI(fetcher=_fetcher(html), fila=fila))
    servico.iniciar("https://oferta.test/m", 3)
    _drenar_ate_fim(servico)
    funil = next(c for c in servico.cartoes() if c.titulo == "Funil")
    preco = next(linha for linha in funil.linhas if linha.rotulo == "Preço")
    assert preco.etiqueta == "indisponível"
    assert "nenhum preço" in preco.valor
    assert any(c.titulo == "Fontes e limitações" for c in servico.cartoes())


@pytest.mark.parametrize(("status", "trecho"), [(403, "recusou"), (429, "muitas requisições")])
def test_bloqueio_vira_erro_claro(tmp_path: Path, status: int, trecho: str) -> None:
    servico = _servico(tmp_path, lambda fila: PipelineNSI(fetcher=_fetcher("<html>x</html>", status), fila=fila))
    servico.iniciar("https://oferta.test/x", 3)
    _drenar_ate_fim(servico)
    assert servico.estado.fase == FASE_ERRO
    assert trecho in servico.estado.erro
    assert servico.estado.etapas[0].status == "erro"
    assert all(e.status == "cancelado" for e in servico.estado.etapas[1:])  # puladas, não "erro"


def test_mesmo_link_duas_vezes_e_clique_duplo(tmp_path: Path) -> None:
    liberar = threading.Event()

    class Lento:
        def __init__(self, fila: queue.Queue) -> None:
            self.cancelamento = threading.Event()
            self.pipeline = PipelineNSI(fetcher=_fetcher(), fila=fila)

        def executar(self, comando):  # noqa: ANN001, ANN202
            liberar.wait(5)
            self.pipeline.cancelamento = self.cancelamento
            return self.pipeline.executar(comando)

    criados: list[Lento] = []

    def fabrica(fila: queue.Queue) -> Lento:
        criados.append(Lento(fila))
        return criados[-1]

    servico = _servico(tmp_path, fabrica)
    assert servico.iniciar("https://oferta.test/a", 3) is None
    assert servico.iniciar("https://oferta.test/a", 3) == "Essa oferta já está sendo analisada."
    assert "rodando" in (servico.iniciar("https://oferta.test/b", 3) or "")
    liberar.set()
    _drenar_ate_fim(servico)
    assert len(criados) == 1


def test_cancelar_no_meio_restaura(tmp_path: Path) -> None:
    servico = _servico(tmp_path, lambda fila: PipelineNSI(fetcher=_fetcher(atraso=0.3), fila=fila))
    servico.iniciar("https://oferta.test/a", 3)
    time.sleep(0.05)
    servico.cancelar()
    _drenar_ate_fim(servico)
    assert servico.estado.fase == FASE_CANCELADO
    assert not servico.rodando
    assert all(e.status in ("ok", "cancelado") for e in servico.estado.etapas)
    assert servico.iniciar("https://oferta.test/a", 3) is None  # pode analisar de novo
    _drenar_ate_fim(servico)


def test_falha_inesperada_vira_notificacao_com_detalhes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fabrica(fila: queue.Queue) -> PipelineNSI:
        pipeline = PipelineNSI(fetcher=_fetcher(), fila=fila)

        def quebra(*args: object, **kwargs: object) -> object:
            raise KeyError("campo estranho")

        monkeypatch.setattr(pipeline.estimador, "estimar", quebra)
        return pipeline

    servico = _servico(tmp_path, fabrica)
    servico.iniciar("https://oferta.test/a", 3)
    notas = _drenar_ate_fim(servico)
    registradas = [n for n in notas if n.registrar]
    assert registradas and "Traceback" in registradas[0].detalhes
    assert any(e.status == "erro" for e in servico.estado.etapas)


def test_excecao_na_thread_vira_erro_sem_derrubar(tmp_path: Path) -> None:
    def fabrica(fila: queue.Queue) -> PipelineNSI:
        raise RuntimeError("fábrica quebrada")

    servico = _servico(tmp_path, fabrica)
    servico.iniciar("https://oferta.test/a", 3)
    notas = _drenar_ate_fim(servico)
    assert servico.estado.fase == FASE_ERRO
    assert any(n.registrar and "fábrica quebrada" in n.texto for n in notas)


def test_inbox_le_arquivo_e_fila_analisa_todas(tmp_path: Path) -> None:
    (tmp_path / "inbox.txt").write_text("# minhas ofertas\nhttps://oferta.test/a\nhttps://oferta.test/b\n",
                                        encoding="utf-8")
    servico = _servico(tmp_path)
    assert [i.url for i in servico.inbox] == ["https://oferta.test/a", "https://oferta.test/b"]
    assert servico.adicionar_inbox("https://oferta.test/a") == "Essa URL já está na lista."
    assert servico.analisar_todas(1) == 2
    fim = time.monotonic() + 10
    while time.monotonic() < fim and (servico.rodando or servico.fila):
        for evento in servico.executor.drenar():
            servico.ao_evento(evento)
        time.sleep(0.01)
    for evento in servico.executor.drenar():
        servico.ao_evento(evento)
    assert all(i.status not in ("na fila", "analisando") for i in servico.inbox)
    assert "# minhas ofertas" in (tmp_path / "inbox.txt").read_text(encoding="utf-8")



def test_sugestao_do_radar_entra_na_lista_e_persiste(tmp_path: Path) -> None:
    servico = _servico(tmp_path)
    abertos: list[str] = []
    servico.abrir_link = abertos.append
    payload = {"produto": "Dieta 21 Dias", "link_anuncios": "https://www.facebook.com/ads/library/?q=Dieta+21+Dias"}
    assert servico.adicionar_radar(payload) is None
    assert servico.adicionar_radar(payload) == "Esse produto do Radar já está na lista."
    item = servico.inbox[-1]
    assert item.origem == "radar" and item.produto == "Dieta 21 Dias"
    recarregado = _servico(tmp_path)
    assert recarregado.inbox[-1].produto == "Dieta 21 Dias" and recarregado.inbox[-1].origem == "radar"
    assert recarregado.analisar_todas(1) == 0  # sugestão do Radar não vai para a fila de análise de página
    assert servico.abrir_sugestao(item.url) and abertos == [item.url]
