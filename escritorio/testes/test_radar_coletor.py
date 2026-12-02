"""Radar de Reclamações — coletor: só /empresa/, robots.txt, ritmo, bloqueio sem contornar e LGPD."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import httpx
import pytest

from escritorio.ia.nsi_fetcher import FetcherSeguro
from escritorio.ia.privacidade_texto import remover_dados_pessoais
from escritorio.orquestrador.radar_coletor import (
    MODO_ASSISTIDO,
    ColetorRadar,
    ConfigRadar,
    Plataforma,
    RegrasRobots,
    extrair_reclamacoes,
    importar_pagina_salva,
    url_permitida,
)

FIXTURES = Path(__file__).parent / "fixtures" / "radar"
HOJE = date(2026, 12, 2)
ROBOTS = """User-agent: *
Disallow: /respondendo/
Disallow: /busca/
Disallow: /confieaqui/
Disallow: /reclamar/
Allow: /reclamar/$
"""


def _html(nome: str) -> str:
    return (FIXTURES / nome).read_text(encoding="utf-8")


@pytest.mark.parametrize(("url", "ok"), [
    ("https://www.reclameaqui.com.br/empresa/hotmart/", True),
    ("https://www.reclameaqui.com.br/empresa/hotmart/lista-reclamacoes/", True),
    ("https://www.reclameaqui.com.br/empresa/hotmart/lista-reclamacoes/?pagina=2", True),
    ("https://www.reclameaqui.com.br/busca/?q=hotmart", False),
    ("https://www.reclameaqui.com.br/respondendo/x", False),
    ("https://www.reclameaqui.com.br/confieaqui/x", False),
    ("https://www.reclameaqui.com.br/reclamar/hotmart/", False),
    ("https://www.reclameaqui.com.br/hotmart/titulo_AbC123/", False),  # página da reclamação (texto do consumidor)
    ("https://outro-site.com/empresa/hotmart/", False),
    ("http://www.reclameaqui.com.br/empresa/hotmart/", False),
])
def test_so_paginas_publicas_de_empresa(url: str, ok: bool) -> None:
    assert url_permitida(url) is ok


def test_robots_respeitado() -> None:
    regras = RegrasRobots.de_texto(ROBOTS)
    assert regras.permite("https://www.reclameaqui.com.br/empresa/hotmart/")
    assert not regras.permite("https://www.reclameaqui.com.br/busca/?q=x")


class _Rede:
    """Rede simulada: responde por caminho, conta requisições e registra o relógio de cada uma."""

    def __init__(self, paginas: dict[str, tuple[int, str]], relogio: list[float]) -> None:
        self.paginas = paginas
        self.relogio = relogio
        self.pedidos: list[tuple[str, float]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        caminho = request.url.raw_path.decode()
        self.pedidos.append((caminho, self.relogio[0]))
        status, corpo = self.paginas.get(caminho, (404, "nada"))
        return httpx.Response(status, text=corpo)


def _coletor(tmp_path: Path, paginas: dict[str, tuple[int, str]], **config: object) -> tuple[ColetorRadar, _Rede]:
    relogio = [0.0]
    rede = _Rede({"/robots.txt": (200, ROBOTS), **paginas}, relogio)
    fetcher = FetcherSeguro(transporte=httpx.MockTransport(rede), resolver=lambda host: ["104.18.0.1"])

    def dormir(segundos: float) -> None:
        relogio[0] += segundos

    cfg = ConfigRadar(**{"automatica": True, "max_paginas": 3, **config})  # type: ignore[arg-type]
    return ColetorRadar(fetcher, cfg, pasta_cache=tmp_path / "cache", relogio=lambda: relogio[0],
                        dormir=dormir, hoje=lambda: HOJE), rede


HOTMART = Plataforma(chave="hotmart", nome="Hotmart", slug="hotmart")


def test_coleta_confirma_slug_le_lista_e_respeita_ritmo(tmp_path: Path) -> None:
    coletor, rede = _coletor(tmp_path, {
        "/empresa/hotmart/": (200, _html("empresa_hotmart.html")),
        "/empresa/hotmart/lista-reclamacoes/": (200, _html("lista_hotmart.html")),
    })
    resultado = coletor.coletar(HOTMART)
    assert resultado.confirmado and not resultado.bloqueado
    assert len(resultado.reclamacoes) == 3  # 30/11, 01/12 e 02/12; a de 25/11 fica fora da janela de 3 dias
    tempos = [t for _, t in rede.pedidos]
    assert all(b - a >= 3.0 for a, b in zip(tempos, tempos[1:], strict=False))
    caminhos = [c for c, _ in rede.pedidos]
    assert not any(c.startswith(("/busca", "/hotmart/")) for c in caminhos)


def test_limite_de_paginas_por_execucao(tmp_path: Path) -> None:
    lista = _html("lista_hotmart.html").replace(
        "</body>", '<a href="/empresa/hotmart/lista-reclamacoes/?pagina=2">Próxima</a></body>')
    paginas = {"/empresa/hotmart/": (200, _html("empresa_hotmart.html")),
               "/empresa/hotmart/lista-reclamacoes/": (200, lista)}
    for n in range(2, 20):
        paginas[f"/empresa/hotmart/lista-reclamacoes/?pagina={n}"] = (200, lista.replace(
            "pagina=2", f"pagina={n + 1}"))
    coletor, rede = _coletor(tmp_path, paginas, max_paginas=3)
    coletor.coletar(HOTMART)
    assert sum(1 for c, _ in rede.pedidos if c != "/robots.txt") <= 3


@pytest.mark.parametrize(("status", "html"), [(403, "bloqueado.html"), (429, "lista_vazia.html"),
                                              (200, "bloqueado.html")])
def test_bloqueio_vai_para_assistido_sem_nova_tentativa(tmp_path: Path, status: int, html: str) -> None:
    coletor, rede = _coletor(tmp_path, {"/empresa/hotmart/": (status, _html(html))})
    resultado = coletor.coletar(HOTMART)
    assert resultado.bloqueado and resultado.modo == MODO_ASSISTIDO
    assert resultado.motivo
    assert [c for c, _ in rede.pedidos if c != "/robots.txt"] == ["/empresa/hotmart/"]  # uma vez só


def test_coleta_automatica_desligada_nao_toca_a_rede(tmp_path: Path) -> None:
    coletor, rede = _coletor(tmp_path, {}, automatica=False)
    resultado = coletor.coletar(HOTMART)
    assert rede.pedidos == [] and resultado.modo == MODO_ASSISTIDO


def test_lista_vazia(tmp_path: Path) -> None:
    coletor, _ = _coletor(tmp_path, {
        "/empresa/hotmart/": (200, _html("empresa_hotmart.html")),
        "/empresa/hotmart/lista-reclamacoes/": (200, _html("lista_vazia.html").replace("kiwify", "hotmart")),
    })
    resultado = coletor.coletar(HOTMART)
    assert resultado.reclamacoes == [] and not resultado.bloqueado


def test_cache_local_evita_buscar_de_novo(tmp_path: Path) -> None:
    paginas = {"/empresa/hotmart/": (200, _html("empresa_hotmart.html")),
               "/empresa/hotmart/lista-reclamacoes/": (200, _html("lista_hotmart.html"))}
    coletor, rede = _coletor(tmp_path, paginas)
    coletor.coletar(HOTMART)
    antes = len(rede.pedidos)
    coletor.coletar(HOTMART)
    assert len(rede.pedidos) == antes


def test_nada_de_dado_pessoal_de_consumidor() -> None:
    reclamacoes = extrair_reclamacoes(_html("lista_hotmart.html"), "Hotmart", hoje=HOJE, janela_dias=30)
    tudo = repr([r.to_dict() for r in reclamacoes])
    for proibido in ("Maria", "Souza", "João", "Campinas", "Recife", "maria.souza", "98765", "123.456.789-09"):
        assert proibido not in tudo
    campos = set(reclamacoes[0].to_dict())
    assert campos == {"plataforma", "titulo", "produto", "categoria", "data", "status", "link"}


def test_titulo_com_cpf_e_redigido() -> None:
    reclamacoes = extrair_reclamacoes(_html("lista_hotmart.html"), "Hotmart", hoje=HOJE, janela_dias=30)
    cobranca = next(r for r in reclamacoes if "Cobrança" in r.titulo)
    assert "[redigido]" in cobranca.titulo


def test_remover_dados_pessoais() -> None:
    texto = "Fale com ana@x.com ou (21) 99999-0000, CPF 111.222.333-44, CEP 01310-100"
    limpo = remover_dados_pessoais(texto)
    assert "ana@x.com" not in limpo and "99999" not in limpo and "111.222" not in limpo and "01310" not in limpo


def test_importar_pagina_salva_detecta_plataforma(tmp_path: Path) -> None:
    arquivo = tmp_path / "kiwify.html"
    arquivo.write_text(_html("pagina_salva_kiwify.html"), encoding="utf-8")
    importado = importar_pagina_salva(arquivo, [Plataforma("kiwify", "Kiwify", "kiwify")], hoje=HOJE, janela_dias=3)
    assert importado.plataforma is not None and importado.plataforma.chave == "kiwify"
    assert len(importado.reclamacoes) == 2
    assert "Ana" not in repr([r.to_dict() for r in importado.reclamacoes])


def test_importar_pagina_bloqueada_explica(tmp_path: Path) -> None:
    arquivo = tmp_path / "x.html"
    arquivo.write_text(_html("bloqueado.html"), encoding="utf-8")
    importado = importar_pagina_salva(arquivo, [HOTMART], hoje=HOJE, janela_dias=3)
    assert importado.plataforma is None and "verificação" in importado.erro
