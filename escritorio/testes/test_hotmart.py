"""Coletor Hotmart: formato do token e endpoints da API atual. Sem rede (MockTransport)."""

from __future__ import annotations

import asyncio
import base64

import httpx

from escritorio.coletores.hotmart import HOTMART_PRODUTOS, HOTMART_VENDAS, HotmartCollector
from escritorio.config.logging_config import mascarar_segredos

CID, SEC = "id-falso-123", "segredo-falso-456"


def _coletor(rotas: dict[str, dict]) -> tuple[HotmartCollector, list[httpx.Request]]:
    vistos: list[httpx.Request] = []

    def h(req: httpx.Request) -> httpx.Response:
        vistos.append(req)
        if "oauth/token" in str(req.url):
            esperado = "Basic " + base64.b64encode(f"{CID}:{SEC}".encode()).decode()
            if req.headers.get("authorization") != esperado or req.url.params.get("grant_type") != "client_credentials":
                return httpx.Response(401, json={"error": "unauthorized"})
            return httpx.Response(200, json={"access_token": "tok-temp", "expires_in": 3600})
        base = str(req.url).split("?")[0]
        return httpx.Response(200, json=rotas.get(base, {"items": []}))

    c = HotmartCollector(client_id=CID, client_secret=SEC)
    c._client = httpx.AsyncClient(transport=httpx.MockTransport(h))
    return c, vistos


def test_token_usa_basic_e_produtos_vem_de_items():
    produtos = {"items": [{"id": 1, "name": "Curso de Inglês Fluente", "price": 197.0}], "page_info": {}}
    c, vistos = _coletor({HOTMART_PRODUTOS: produtos})
    res = asyncio.run(c.collect())
    assert not res.errors
    assert len(res.ads) == 1 and res.ads[0].niche == "Inglês"
    assert vistos[1].headers["authorization"] == "Bearer tok-temp"
    assert str(vistos[1].url).startswith(HOTMART_PRODUTOS)


def test_conta_sem_produtos_cai_para_vendas_e_nao_inventa_nada():
    c, vistos = _coletor({HOTMART_PRODUTOS: {"items": []}, HOTMART_VENDAS: {"items": []}})
    res = asyncio.run(c.collect())
    assert res.ads == [] and res.errors == []
    assert any(str(v.url).startswith(HOTMART_VENDAS) for v in vistos)


def test_credenciais_erradas_viram_erro_sem_vazar_segredo():
    c = HotmartCollector(client_id=CID, client_secret=SEC)
    c._client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(401, json={})))
    res = asyncio.run(c.collect())
    erro = " ".join(res.errors)
    assert "token" in erro.lower() and SEC not in erro


def test_mascara_client_secret_e_basic():
    t = f"POST https://x/oauth/token?grant_type=client_credentials&client_id={CID}&client_secret={SEC} Basic aWQ6c2VncmVkbw=="
    limpo = mascarar_segredos(t)
    assert SEC not in limpo and CID not in limpo and "aWQ6c2VncmVkbw" not in limpo
