"""Componentes: estados visuais, clique só quando habilitado, campo e lista."""

from __future__ import annotations

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

from collections.abc import Iterator  # noqa: E402

import pygame  # noqa: E402
import pytest  # noqa: E402

from escritorio.ui import tema  # noqa: E402
from escritorio.ui.componentes import (  # noqa: E402
    Dialogo,
    EstadoCampo,
    EstadoLista,
    EstadoRolagem,
    EstadoVisual,
    Etapa,
    GerenciadorToasts,
    Interacao,
    ItemLista,
    badge,
    botao,
    campo,
    cartao,
    desenhar_dialogo,
    interruptor,
    lista,
    painel,
    segmentado,
    stepper,
    texto_rolavel,
    tooltip,
)


@pytest.fixture()
def sup() -> Iterator[pygame.Surface]:
    pygame.init()
    yield pygame.Surface((800, 600))
    pygame.quit()


def test_estados_visuais() -> None:
    ui = Interacao()
    r = pygame.Rect(10, 10, 100, 30)
    ui.novo_frame((500, 500), False, 0.016)
    assert ui.estado("b", r) is EstadoVisual.NORMAL
    ui.novo_frame((20, 20), False, 0.016)
    assert ui.estado("b", r) is EstadoVisual.HOVER
    ui.novo_frame((20, 20), True, 0.016)
    assert ui.estado("b", r) is EstadoVisual.PRESSIONADO
    ui.novo_frame((500, 500), False, 0.016)
    ui.foco = "b"
    assert ui.estado("b", r) is EstadoVisual.FOCO
    assert ui.estado("b", r, desabilitado=True) is EstadoVisual.DESABILITADO


def test_hover_animado_em_150ms() -> None:
    ui = Interacao()
    r = pygame.Rect(0, 0, 10, 10)
    ui.novo_frame((5, 5), False, 0.05)
    ui.estado("b", r)
    assert 0.2 < ui.progresso_hover("b") < 0.5
    for _ in range(3):
        ui.estado("b", r)
    assert ui.progresso_hover("b") == 1.0


@pytest.mark.parametrize("variante", ["primario", "secundario", "perigo", "fantasma"])
def test_botao_desabilitado_nao_clica(sup: pygame.Surface, variante: str) -> None:
    q = tema.Quadro()
    ui = Interacao()
    r = pygame.Rect(10, 10, 140, 32)
    botao(sup, q, ui, r, "Analisar", "analisar", variante=variante, desabilitado=True)
    assert q.clique_em(r.center) is None
    assert q.achar("Analisar").habilitado is False
    q2 = tema.Quadro()
    botao(sup, q2, ui, r, "Analisar", "analisar", variante=variante)
    assert q2.clique_em(r.center).acao == "analisar"


def test_botao_icone_exige_tooltip(sup: pygame.Surface) -> None:
    q = tema.Quadro()
    r = pygame.Rect(0, 0, 32, 32)
    botao(sup, q, Interacao(), r, "Colar URL", "colar", variante="icone", icone_nome="colar")
    assert q.tooltip_em(r.center) == "Colar URL"
    with pytest.raises(ValueError):
        botao(sup, q, Interacao(), r, "x", "x", variante="icone")


def test_campo_edita_e_valida(sup: pygame.Surface) -> None:
    estado = EstadoCampo(validador=lambda s: None if s.startswith("http") else "URL inválida")
    estado.inserir("abc")
    assert estado.texto == "abc" and estado.cursor == 3
    estado.processar(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_BACKSPACE, mod=0, unicode=""))
    assert estado.texto == "ab"
    estado.processar(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_HOME, mod=0, unicode=""))
    estado.processar(pygame.event.Event(pygame.TEXTINPUT, text="x"))
    assert estado.texto == "xab"
    assert estado.validar() is False and estado.erro == "URL inválida"
    q = tema.Quadro()
    campo(sup, q, Interacao(), pygame.Rect(10, 10, 300, 70), estado, "url", rotulo="URL")
    assert any(t == "URL inválida" for _, _, t in q.textos)  # mensagem inline, não popup
    estado.inserir("y")
    assert estado.erro is None  # digitar limpa o erro


def test_lista_seleciona_e_rola(sup: pygame.Surface) -> None:
    itens = [ItemLista(str(i), f"Item {i}", "sub") for i in range(30)]
    estado = EstadoLista()
    q = tema.Quadro()
    r = pygame.Rect(0, 0, 300, 200)
    lista(sup, q, Interacao(), r, itens, estado, "sel", "lista")
    alvo = q.clique_em((50, 30))
    assert alvo.acao == "sel" and alvo.dado == "0"
    estado.rolar(-3)
    assert estado.deslocamento > 0
    assert q.rolavel_em((10, 10)) == "lista"
    vazia = tema.Quadro()
    lista(sup, vazia, Interacao(), r, [], EstadoLista(), "sel", "lista", vazio="Sem ofertas")
    assert any(t == "Sem ofertas" for _, _, t in vazia.textos)


def test_toast_expira_e_tem_ver_detalhes(sup: pygame.Surface) -> None:
    agora = [100.0]
    toasts = GerenciadorToasts(relogio=lambda: agora[0])
    t = toasts.adicionar("Falhou", "perigo", detalhes="Traceback ...")
    q = tema.Quadro()
    toasts.desenhar(sup, q, Interacao(), pygame.Rect(0, 0, 800, 600))
    assert q.achar("Ver detalhes").dado == t.ident
    agora[0] += 60
    assert toasts.visiveis() == []


def test_dialogo_confirmar_cancelar(sup: pygame.Surface) -> None:
    q = tema.Quadro()
    rect = desenhar_dialogo(sup, q, Interacao(), pygame.Rect(0, 0, 800, 600),
                            Dialogo("Gerar material?", "Vai usar o LLM local.", "gerar", rotulo_confirmar="Gerar"))
    assert pygame.Rect(0, 0, 800, 600).contains(rect)
    assert q.achar("Gerar").acao == "dialogo_confirmar"
    assert q.achar("Cancelar").acao == "dialogo_cancelar"


def test_outros_componentes_desenham(sup: pygame.Surface) -> None:
    q = tema.Quadro()
    ui = Interacao()
    interno = cartao(sup, q, pygame.Rect(0, 0, 300, 200), "Veredito", faixa=(255, 0, 0))
    assert interno.width < 300
    conteudo = painel(sup, q, pygame.Rect(300, 0, 300, 300), "Agente", subtitulo="Diretor")
    assert conteudo.y > 0
    badge(sup, q, (10, 250), "VALE TESTAR", "sucesso")
    segmentado(sup, q, ui, pygame.Rect(10, 300, 180, 32), [(1, "1"), (2, "2"), (3, "3")], 3, "nivel")
    assert q.achar("2").dado == 2
    interruptor(sup, q, ui, (10, 350), True, "Modo Natal", "natal")
    assert q.achar("Modo Natal").acao == "natal"
    stepper(sup, q, pygame.Rect(400, 320, 300, 240), [Etapa("Coletor", "ok"), Etapa("Tráfego", "rodando"),
                                                      Etapa("Estimador", "erro", "sem preço")], 1.0)
    texto_rolavel(sup, q, pygame.Rect(10, 400, 300, 100), "# Título\n" + "linha\n" * 50, EstadoRolagem(), "md")
    assert q.rolavel_em((20, 420)) == "md"
    r = tooltip(sup, pygame.Rect(0, 0, 800, 600), (790, 590), "Dica longa " * 20)
    assert pygame.Rect(0, 0, 800, 600).contains(r)
