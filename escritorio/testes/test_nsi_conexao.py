"""Bloqueio de rede interna na hora da conexão (DNS que muda), IPv6 interno e leitura com teto."""

from __future__ import annotations

from typing import Any

import httpcore
import httpx
import pytest

from escritorio.ia import nsi_fetcher
from escritorio.ia.nsi_fetcher import BackendSeguro, FetcherSeguro, UrlInvalida, ip_e_interno

IP_PUBLICO = "93.184.216.34"


@pytest.mark.parametrize("ip", [
    "127.0.0.1", "10.0.0.5", "192.168.1.1", "172.16.0.1", "169.254.169.254", "100.64.0.1", "0.0.0.0",
    "::1", "::", "fc00::1", "fd12:3456::1", "fe80::1", "::ffff:127.0.0.1", "::ffff:10.0.0.1",
    "2002:7f00:1::", "2002:c0a8:101::", "ff02::1", "lixo",
])
def test_ip_interno(ip: str) -> None:
    assert ip_e_interno(ip)


@pytest.mark.parametrize("ip", [IP_PUBLICO, "8.8.8.8", "2606:4700:4700::1111", "::ffff:8.8.8.8"])
def test_ip_publico(ip: str) -> None:
    assert not ip_e_interno(ip)


class _Interno(httpcore.NetworkBackend):
    """Backend interno falso: só registra onde tentaram conectar."""

    def __init__(self) -> None:
        self.conexoes: list[str] = []

    def connect_tcp(self, host: str, port: int, timeout: float | None = None, local_address: str | None = None,
                    socket_options: Any = None) -> httpcore.NetworkStream:
        self.conexoes.append(host)
        raise httpcore.ConnectError("sem rede no teste")

    def connect_unix_socket(self, path: str, timeout: float | None = None,
                            socket_options: Any = None) -> httpcore.NetworkStream:
        raise httpcore.ConnectError("sem unix socket")

    def sleep(self, seconds: float) -> None:
        return None


def test_backend_recusa_ip_interno_sem_conectar() -> None:
    interno = _Interno()
    backend = BackendSeguro(resolver=lambda host: [IP_PUBLICO, "10.0.0.5"], interno=interno)
    with pytest.raises(UrlInvalida, match="interno"):
        backend.connect_tcp("oferta.test", 443)
    assert interno.conexoes == []


def test_backend_conecta_no_ip_checado_nao_no_nome() -> None:
    interno = _Interno()
    backend = BackendSeguro(resolver=lambda host: [IP_PUBLICO], interno=interno)
    with pytest.raises(httpcore.ConnectError):
        backend.connect_tcp("oferta.test", 443)
    assert interno.conexoes == [IP_PUBLICO]


def test_backend_nome_que_nao_resolve() -> None:
    with pytest.raises(nsi_fetcher.HostNaoResolvido):
        BackendSeguro(resolver=lambda host: [], interno=_Interno()).connect_tcp("x.test", 80)


def test_dns_que_muda_entre_checagem_e_conexao_e_recusado() -> None:
    """DNS rebinding: na checagem o nome é público; na conexão, aponta para a rede local."""
    respostas = iter([[IP_PUBLICO], ["127.0.0.1"]])
    interno = _Interno()
    fetcher = FetcherSeguro(resolver=lambda host: next(respostas), backend_interno=interno)
    with pytest.raises(UrlInvalida, match="interno"):
        fetcher.buscar("https://oferta.test/")
    assert interno.conexoes == []


def test_sem_transporte_injetado_usa_o_transporte_seguro() -> None:
    fetcher = FetcherSeguro(resolver=lambda host: [IP_PUBLICO])
    with fetcher._cliente() as cliente:
        assert isinstance(cliente._transport, nsi_fetcher.TransporteSeguro)


def test_leitura_para_no_teto_sem_baixar_tudo() -> None:
    lidos: list[int] = []

    class Corpo(httpx.SyncByteStream):
        def __iter__(self):  # noqa: ANN204
            for _ in range(1000):
                lidos.append(1)
                yield b"x" * 1024

    fetcher = FetcherSeguro(max_bytes=10 * 1024, resolver=lambda host: [IP_PUBLICO],
                            transporte=httpx.MockTransport(lambda r: httpx.Response(200, stream=Corpo())))
    resposta = fetcher.buscar("https://oferta.test/")
    assert resposta.truncado
    assert len(resposta.texto) <= 10 * 1024
    assert len(lidos) < 20  # parou logo depois do teto
