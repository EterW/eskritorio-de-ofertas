"""Ferramenta que move chaves do settings.json para o ambiente (Windows simulado, chaves falsas)."""

from __future__ import annotations

import json

from escritorio.config.mover_chaves import mover


def _arquivo(tmp_path, **campos):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"monthly_goal": 2000, "groq_api_key": "", **campos}, ensure_ascii=False), encoding="utf-8")
    return p


def test_move_confere_e_so_entao_apaga(tmp_path):
    ambiente: dict[str, str] = {}
    p = _arquivo(tmp_path, groq_api_key="gsk_FALSA123", cloudflare_api_token="cf_FALSA")
    rel = mover(p, gravar=ambiente.__setitem__, ler=ambiente.get)
    assert ambiente == {"GROQ_API_KEY": "gsk_FALSA123", "CLOUDFLARE_API_TOKEN": "cf_FALSA"}
    dados = json.loads(p.read_text(encoding="utf-8"))
    assert dados["groq_api_key"] == "" and dados["cloudflare_api_token"] == "" and dados["monthly_goal"] == 2000
    assert all("FALSA" not in situacao for _, situacao in rel)       # nunca mostra o valor


def test_nao_apaga_se_nao_conseguiu_gravar(tmp_path):
    p = _arquivo(tmp_path, groq_api_key="gsk_FALSA123")
    mover(p, gravar=lambda n, v: None, ler=lambda n: None)
    assert json.loads(p.read_text(encoding="utf-8"))["groq_api_key"] == "gsk_FALSA123"


def test_nao_sobrescreve_valor_diferente_que_ja_existe(tmp_path):
    ambiente = {"GROQ_API_KEY": "gsk_OUTRA"}
    p = _arquivo(tmp_path, groq_api_key="gsk_FALSA123")
    rel = mover(p, gravar=ambiente.__setitem__, ler=ambiente.get)
    assert ambiente["GROQ_API_KEY"] == "gsk_OUTRA"
    assert json.loads(p.read_text(encoding="utf-8"))["groq_api_key"] == "gsk_FALSA123"
    assert "OUTRO valor" in rel[0][1]


def test_ja_igual_no_ambiente_so_apaga_do_arquivo(tmp_path):
    ambiente = {"GROQ_API_KEY": "gsk_FALSA123"}
    p = _arquivo(tmp_path, groq_api_key="gsk_FALSA123")
    mover(p, gravar=lambda n, v: (_ for _ in ()).throw(AssertionError("não devia gravar")), ler=ambiente.get)
    assert json.loads(p.read_text(encoding="utf-8"))["groq_api_key"] == ""
