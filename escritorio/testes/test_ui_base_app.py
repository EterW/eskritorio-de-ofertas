"""Executor de trabalhos, tratamento central de erros e preferências."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from escritorio.ui import erros, prefs, trabalhos


def _esperar(executor: trabalhos.Executor, nome: str, timeout: float = 3.0) -> list[trabalhos.EventoTrabalho]:
    eventos: list[trabalhos.EventoTrabalho] = []
    fim = time.monotonic() + timeout
    while time.monotonic() < fim:
        eventos.extend(executor.drenar())
        if not executor.rodando(nome) and any(e.final for e in eventos):
            return eventos
        time.sleep(0.01)
    raise AssertionError(f"trabalho {nome} não terminou: {eventos}")


# ---------------------------------------------------------------- trabalhos

def test_trabalho_emite_progresso_e_conclui() -> None:
    ex = trabalhos.Executor()

    def tarefa(ctl: trabalhos.ControleTrabalho) -> int:
        ctl.emitir({"passo": 1})
        return 42

    assert ex.submeter("t", tarefa) is True
    eventos = _esperar(ex, "t")
    assert [e.tipo for e in eventos] == [trabalhos.PROGRESSO, trabalhos.CONCLUIDO]
    assert eventos[-1].dados == 42


def test_nao_submete_duas_vezes_o_mesmo_trabalho() -> None:
    ex = trabalhos.Executor()
    liberar = threading.Event()
    ex.submeter("t", lambda ctl: liberar.wait(2))
    assert ex.submeter("t", lambda ctl: None) is False
    liberar.set()
    _esperar(ex, "t")
    ex.encerrar()


def test_cancelar_interrompe_e_avisa() -> None:
    ex = trabalhos.Executor()

    def longa(ctl: trabalhos.ControleTrabalho) -> None:
        while not ctl.cancelado:
            time.sleep(0.01)

    ex.submeter("t", longa)
    ex.cancelar("t")
    eventos = _esperar(ex, "t")
    assert eventos[-1].tipo == trabalhos.CANCELADO


def test_excecao_vira_evento_de_erro_com_detalhe() -> None:
    ex = trabalhos.Executor()

    def quebra(ctl: trabalhos.ControleTrabalho) -> None:
        raise ValueError("deu ruim")

    ex.submeter("t", quebra)
    eventos = _esperar(ex, "t")
    assert eventos[-1].tipo == trabalhos.ERRO
    assert "deu ruim" in eventos[-1].mensagem
    assert "Traceback" in eventos[-1].detalhe


def test_encerrar_junta_todas_as_threads() -> None:
    ex = trabalhos.Executor()
    for i in range(3):
        ex.submeter(f"t{i}", lambda ctl: [time.sleep(0.01) for _ in iter(lambda: ctl.cancelado, True)])
    assert ex.encerrar(timeout=2.0) is True
    assert not any(t.is_alive() for t in threading.enumerate() if t.name.startswith("trabalho-"))


# ---------------------------------------------------------------- erros

def test_central_de_erros_loga_traceback_e_avisa(tmp_path: Path) -> None:
    avisos: list[erros.Aviso] = []
    central = erros.CentralErros(tmp_path / "app.log", avisos.append)

    def acao() -> None:
        raise RuntimeError("falhou token=abc123segredo")

    assert central.protegido("Botão X", acao) is None
    assert len(avisos) == 1
    assert "Botão X" in avisos[0].titulo
    assert "Traceback" in avisos[0].detalhes
    conteudo = (tmp_path / "app.log").read_text(encoding="utf-8")
    assert "Traceback" in conteudo and "RuntimeError" in conteudo
    assert "abc123segredo" not in conteudo
    assert "abc123segredo" not in avisos[0].detalhes
    central.fechar()


def test_protegido_devolve_resultado_sem_erro(tmp_path: Path) -> None:
    central = erros.CentralErros(tmp_path / "app.log", lambda aviso: None)
    assert central.protegido("ok", lambda: 7) == 7
    central.fechar()


# ---------------------------------------------------------------- prefs

def test_prefs_padrao_e_persistencia(tmp_path: Path) -> None:
    caminho = tmp_path / "ui_prefs.json"
    p = prefs.carregar(caminho)
    assert p.tela == "escritorio" and p.modo_natal == "ligado"
    p.tela = "ofertas"
    p.modo_natal = "desligado"
    p.largura, p.altura = 1600, 900
    prefs.salvar(p, caminho)
    lido = prefs.carregar(caminho)
    assert (lido.tela, lido.modo_natal, lido.largura, lido.altura) == ("ofertas", "desligado", 1600, 900)


def test_prefs_invalidas_caem_no_padrao(tmp_path: Path) -> None:
    caminho = tmp_path / "ui_prefs.json"
    caminho.write_text(json.dumps({"tela": "nao_existe", "modo_natal": "talvez", "largura": 10, "extra": 1}),
                       encoding="utf-8")
    p = prefs.carregar(caminho)
    assert p.tela == "escritorio"
    assert p.modo_natal == "ligado"
    assert p.largura >= prefs.LARGURA_MIN
    caminho.write_text("{quebrado", encoding="utf-8")
    assert prefs.carregar(caminho).tela == "escritorio"
