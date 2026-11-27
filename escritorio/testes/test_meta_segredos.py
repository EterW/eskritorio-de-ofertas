"""Meta Ads: erro legível sem token, e o log nunca grava segredos. Sem rede (MockTransport)."""

from __future__ import annotations

import asyncio
import logging

import httpx

from escritorio.coletores.meta_ads import MetaAdsCollector
from escritorio.config.logging_config import configure_logging, mascarar_segredos

TOKEN = "EAAtesteFalsoNaoReal1234567890abcdefXYZ"
ERRO_PERMISSAO = {
    "error": {
        "message": "Application does not have permission for this action",
        "type": "OAuthException",
        "code": 10,
        "error_subcode": 2332002,
    }
}


def _coletor(handler) -> tuple[MetaAdsCollector, list[httpx.Request]]:
    vistos: list[httpx.Request] = []

    def h(req: httpx.Request) -> httpx.Response:
        vistos.append(req)
        return handler(req)

    c = MetaAdsCollector(access_token=TOKEN)
    c._client = httpx.AsyncClient(transport=httpx.MockTransport(h))
    return c, vistos


def test_permissao_negada_vira_mensagem_clara_sem_token():
    c, vistos = _coletor(lambda r: httpx.Response(400, json=ERRO_PERMISSAO))
    res = asyncio.run(c.collect())
    assert len(vistos) == 1  # 400 não tenta de novo
    erro = " ".join(res.errors)
    assert "facebook.com/ads/library/api" in erro and "10/2332002" in erro
    assert TOKEN not in erro and "access_token" not in erro


def test_token_expirado_190():
    corpo = {"error": {"message": "Error validating access token", "code": 190, "error_subcode": 463}}
    c, _ = _coletor(lambda r: httpx.Response(400, json=corpo))
    erro = " ".join(asyncio.run(c.collect()).errors)
    assert "token inválido ou expirado" in erro and TOKEN not in erro


def test_data_minima_no_formato_aaaa_mm_dd():
    c, vistos = _coletor(lambda r: httpx.Response(200, json={"data": []}))
    asyncio.run(c.collect())
    data = vistos[0].url.params["ad_delivery_date_min"]
    assert len(data) == 10 and data[4] == "-" and data[7] == "-"


def test_mascarar_segredos_cobre_meta_telegram_discord():
    texto = (
        f"GET https://graph.facebook.com/v27.0/ads_archive?access_token={TOKEN}&limit=5 "
        "POST https://api.telegram.org/bot123456:ABCdef-ghi/sendMessage "
        "https://discord.com/api/webhooks/123/segredoDoWebhook "
        f"solto {TOKEN}"
    )
    limpo = mascarar_segredos(texto)
    assert TOKEN not in limpo and "ABCdef" not in limpo and "segredoDoWebhook" not in limpo
    assert "access_token=***&limit=5" in limpo and "bot***/sendMessage" in limpo


def test_log_em_arquivo_nao_grava_token(tmp_path):
    log = tmp_path / "x.log"
    configure_logging(log)
    try:
        logging.getLogger("httpx").info("HTTP Request: GET https://x/?access_token=%s", TOKEN)
        try:
            raise RuntimeError(f"falhou em https://graph.facebook.com/?access_token={TOKEN}")
        except RuntimeError:
            logging.getLogger("teste").exception("erro com traceback")
        for h in logging.getLogger().handlers:
            h.flush()
        conteudo = log.read_text(encoding="utf-8")
        assert TOKEN not in conteudo
        assert "access_token=***" in conteudo  # o traceback ficou, só sem o segredo
        assert "HTTP Request" not in conteudo  # httpx em INFO não grava mais URLs
    finally:
        root = logging.getLogger()
        for h in list(root.handlers):
            if getattr(h, "_escritorio_handler", False):
                root.removeHandler(h)
                h.close()
