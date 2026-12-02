"""Testes do bloqueio de endereço interno no fetcher do agente NSI.

Regra 3 da especificação: só http/https, e nunca endereços internos —
inclusive quando o redirecionamento de um host público aponta para a rede
local.
"""

from __future__ import annotations

import httpx
import pytest

from escritorio.ia.nsi_fetcher import (
    ErroFetcher,
    FetcherSeguro,
    UrlInvalida,
    checar_url_publica,
    extrair_urls,
    ip_e_interno,
    normalizar_url,
)

# Resolver de teste: todo host de nome falso resolve para um IP público.
RESOLVER_FALSO = lambda host: ["93.184.216.34"]  # noqa: E731


class TestNormalizacao:
    def test_aceita_http_e_https(self):
        assert normalizar_url("https://exemplo.com/a") == "https://exemplo.com/a"
        assert normalizar_url("http://exemplo.com/a") == "http://exemplo.com/a"

    def test_sem_esquema_vira_https(self):
        # O caminho vazio vira "/" — é a normalização de URL, não um erro.
        assert normalizar_url("exemplo.com") == "https://exemplo.com/"
        assert normalizar_url("exemplo.com/a") == "https://exemplo.com/a"

    @pytest.mark.parametrize(
        "url",
        [
            "file:///C:/Windows/System32/config/SAM",
            "ftp://exemplo.com/arquivo",
            "data:text/html,<h1>oi</h1>",
            "javascript:alert(1)",
            "gopher://exemplo.com",
        ],
    )
    def test_esquemas_bloqueados(self, url: str):
        with pytest.raises(UrlInvalida):
            normalizar_url(url)

    def test_url_vazia(self):
        with pytest.raises(UrlInvalida):
            normalizar_url("   ")


class TestIpInterno:
    @pytest.mark.parametrize(
        "ip",
        [
            "127.0.0.1",
            "127.10.20.30",
            "10.0.0.1",
            "192.168.1.1",
            "172.16.0.1",
            "169.254.169.254",   # metadata de nuvem
            "0.0.0.0",
            "::1",
            "fe80::1",
            "fc00::1",
            "ff02::1",
            "2001:db8::1",
        ],
    )
    def test_ips_internos(self, ip: str):
        assert ip_e_interno(ip) is True

    @pytest.mark.parametrize("ip", ["8.8.8.8", "1.1.1.1", "2001:4860:4860::8888"])
    def test_ips_publicos(self, ip: str):
        assert ip_e_interno(ip) is False

    def test_texto_invalido_e_tratado_como_interno(self):
        assert ip_e_interno("não é ip") is True


class TestBloqueioDeUrl:
    @pytest.mark.parametrize(
        "url",
        [
            "http://localhost:8080/admin",
            "http://127.0.0.1/",
            "https://127.0.0.1/",
            "http://[::1]:3000/",
            "http://10.0.0.5/",
            "http://192.168.0.1/",
            "http://169.254.169.254/latest/meta-data/",
            "http://servidor.local/",
            "http://maquina.internal/",
            "http://api.localhost/",
        ],
    )
    def test_urls_internas_sao_bloqueadas(self, url: str):
        with pytest.raises(UrlInvalida):
            checar_url_publica(url)

    def test_url_publica_passa(self):
        assert checar_url_publica("https://example.com/pagina") == "https://example.com/pagina"

    def test_url_publica_passa_com_resolver_injetado(self):
        assert (
            checar_url_publica("https://site-publico-fake.test/x", RESOLVER_FALSO)
            == "https://site-publico-fake.test/x"
        )

    def test_host_que_resolve_para_ip_interno_e_bloqueado(self, monkeypatch):
        monkeypatch.setattr(
            "escritorio.ia.nsi_fetcher._resolver",
            lambda host: ["127.0.0.1"],
        )
        with pytest.raises(UrlInvalida, match="endereço interno"):
            checar_url_publica("https://site-publico-fake.test/")

    def test_host_que_nao_resolve_e_bloqueado(self, monkeypatch):
        monkeypatch.setattr("escritorio.ia.nsi_fetcher._resolver", lambda host: [])
        with pytest.raises(UrlInvalida, match="não resolve"):
            checar_url_publica("https://nao-existe-fake.test/")


class TestRedirecionamento:
    """Um host público pode responder 302 apontando para a rede local."""

    def _transportador(self, respostas: dict[str, httpx.Response]):
        def handler(request: httpx.Request) -> httpx.Response:
            return respostas.get(str(request.url), httpx.Response(404, text="nao encontrado"))

        return httpx.MockTransport(handler)

    def test_redirecionamento_para_interno_e_bloqueado(self):
        respostas = {
            "https://publico-fake.test/": httpx.Response(
                302, headers={"location": "http://127.0.0.1:8080/segredo"}
            ),
        }
        fetcher = FetcherSeguro(
            transporte=self._transportador(respostas), resolver=RESOLVER_FALSO
        )
        with pytest.raises(UrlInvalida):
            fetcher.buscar("https://publico-fake.test/")

    def test_redirecionamento_para_file_e_bloqueado(self):
        respostas = {
            "https://publico-fake.test/": httpx.Response(
                302, headers={"location": "file:///C:/Windows/System32/config/SAM"}
            ),
        }
        fetcher = FetcherSeguro(
            transporte=self._transportador(respostas), resolver=RESOLVER_FALSO
        )
        with pytest.raises(UrlInvalida):
            fetcher.buscar("https://publico-fake.test/")

    def test_redirecionamento_para_host_que_resolve_para_interno_e_bloqueado(self):
        """Host público redireciona para um nome que resolve para 127.0.0.1."""
        respostas = {
            "https://publico-fake.test/": httpx.Response(
                302, headers={"location": "https://dns-reverso-fake.test/"}
            ),
        }
        def resolver(host: str) -> list[str]:
            return ["127.0.0.1"] if "dns-reverso" in host else ["93.184.216.34"]

        fetcher = FetcherSeguro(
            transporte=self._transportador(respostas), resolver=resolver
        )
        with pytest.raises(UrlInvalida, match="endereço interno"):
            fetcher.buscar("https://publico-fake.test/")

    def test_redirecionamento_publico_e_seguido(self):
        respostas = {
            "https://publico-fake.test/": httpx.Response(
                302, headers={"location": "https://outro-publico-fake.test/final"}
            ),
            "https://outro-publico-fake.test/final": httpx.Response(200, text="<h1>ok</h1>"),
        }
        fetcher = FetcherSeguro(
            transporte=self._transportador(respostas), resolver=RESOLVER_FALSO
        )
        resposta = fetcher.buscar("https://publico-fake.test/")
        assert resposta.status == 200
        assert resposta.url_final == "https://outro-publico-fake.test/final"
        assert resposta.redirecionamentos == ["https://publico-fake.test/"]

    def test_limite_de_redirecionamentos(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(302, headers={"location": "https://loop-fake.test/"})

        fetcher = FetcherSeguro(
            transporte=httpx.MockTransport(handler),
            max_redirecionamentos=2,
            resolver=RESOLVER_FALSO,
        )
        with pytest.raises(ErroFetcher, match="redirecionamentos"):
            fetcher.buscar("https://loop-fake.test/")

    def test_erro_de_rede_vira_erro_fetcher(self):
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("sem rota", request=request)

        fetcher = FetcherSeguro(transporte=httpx.MockTransport(handler), resolver=RESOLVER_FALSO)
        with pytest.raises(ErroFetcher):
            fetcher.buscar("https://publico-fake.test/")

    def test_html_grande_e_truncado(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="x" * 5000)

        fetcher = FetcherSeguro(
            transporte=httpx.MockTransport(handler), max_bytes=100, resolver=RESOLVER_FALSO
        )
        resposta = fetcher.buscar("https://publico-fake.test/")
        assert resposta.truncado
        assert len(resposta.texto) == 100


class TestExtracaoDeUrls:
    def test_extrai_urls_sem_duplicar(self):
        texto = "olá https://a.test/x e de novo https://a.test/x, depois https://b.test/y."
        assert extrair_urls(texto) == ["https://a.test/x", "https://b.test/y"]

    def test_texto_sem_url(self):
        assert extrair_urls("sem url aqui") == []
