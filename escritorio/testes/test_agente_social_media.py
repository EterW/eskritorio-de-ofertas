"""PASSO 4 — Agente Social Media: prompt, fluxo e persistência.

Nenhum teste toca a rede: o cliente Ollama é sempre um falso (mock). O banco
é o SQLite temporário dos fixtures e os relatórios vão para um tmp_path.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from escritorio.agentes_reais.social_media import (
    FORMATO_CARROSSEL,
    FORMATO_LEGENDA,
    FORMATO_VIDEO,
    SocialMediaService,
    TEMA_PADRAO,
)
from escritorio.ia.prompts_social import (
    SOCIAL_MEDIA_SYSTEM_PROMPT,
    montar_prompt_social,
)
from escritorio.ia.schemas_social import STATUS_APROVADO, STATUS_RASCUNHO


PROPOSTA_GANCHOS = {
    "ganchos": [
        "Seu pixel não dispara no momento da compra.",
        "Três ferramentas, duas assinaturas, um buraco no funil.",
        "A VSL roda na Fuzenix. A venda cai na Eduzz.",
    ],
    "tema_escolhido": TEMA_PADRAO,
}


class ClienteOllamaFalso:
    """Cliente Ollama falso: devolve respostas JSON pré-programadas.

    Respostas que não casem com o schema pedido são devolvidas na ordem;
    o teste decide quantas chamadas o fluxo vai fazer.
    """

    def __init__(self, respostas: list[dict[str, Any]]) -> None:
        self.respostas = list(respostas)
        self.chamadas: list[dict[str, Any]] = []

    async def chat_json_livre(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        json_schema: dict[str, Any],
        max_attempts: int = 2,
    ) -> dict[str, Any]:
        self.chamadas.append(
            {"model": model, "messages": list(messages), "json_schema": json_schema}
        )
        if not self.respostas:
            raise RuntimeError("Cliente falso sem respostas restantes")
        return self.respostas.pop(0)


def _video_payload(**kwargs) -> dict[str, Any]:
    dados = {
        "tema": TEMA_PADRAO,
        "formato": FORMATO_VIDEO,
        "ganchos": [
            "Seu pixel não dispara no momento da compra.",
            "Três ferramentas, duas assinaturas, um buraco no funil.",
            "A VSL roda na Fuzenix. A venda cai na Eduzz.",
        ],
        "blocos": [
            {"tempo": "0-3s", "fala": "Seu pixel não dispara na compra.", "visual": "[tela: evento zerado]"},
            {"tempo": "38-45s", "fala": "Comenta ORBITA que te mando o passo a passo.", "visual": "[seta]"},
        ],
        "cta": "Comenta ORBITA que te mando o passo a passo.",
        "hashtags": ["#vsl", "#pixel", "#eduzz"],
        "duracao_s": 45,
    }
    dados.update(kwargs)
    return dados


def _servico(repository, tmp_path: Path, respostas: list[dict[str, Any]]) -> SocialMediaService:
    return SocialMediaService(
        repository=repository,
        client=ClienteOllamaFalso(respostas),
        reports_dir=tmp_path / "relatorios" / "social_media",
        model="qwen3:8b",
    )


# ===== Prompt =====


def test_prompt_menciona_o_papel_do_agente():
    assert "Social Media" in SOCIAL_MEDIA_SYSTEM_PROMPT
    assert "português do brasil" in SOCIAL_MEDIA_SYSTEM_PROMPT.casefold()


def test_prompt_tem_os_papeis_fixos_das_plataformas():
    assert "Fuzenix" in SOCIAL_MEDIA_SYSTEM_PROMPT
    assert "Órbita" in SOCIAL_MEDIA_SYSTEM_PROMPT
    assert "conversão" in SOCIAL_MEDIA_SYSTEM_PROMPT
    assert "vendas" in SOCIAL_MEDIA_SYSTEM_PROMPT


def test_prompt_proibe_promessa_e_exige_cta():
    texto = SOCIAL_MEDIA_SYSTEM_PROMPT.casefold()
    assert "não prometa" in texto or "nunca prometa" in texto
    assert "cta" in texto


def test_prompt_injeta_a_base_do_passo_1():
    prompt = montar_prompt_social(base=None)
    texto = prompt.casefold()
    assert "eduzz" in texto
    assert "eduzz é plataforma de vendas e pagamentos" in texto
    assert "vsl interativa" in texto
    assert "confirmar" in texto


def test_prompt_injeta_o_tema_e_o_formato():
    prompt = montar_prompt_social(
        base=None,
        tema="Tema de teste",
        formato=FORMATO_VIDEO,
        palavra_cta="ORBITA",
        link="link da bio",
        eh_afiliado=False,
    )
    assert "Tema de teste" in prompt
    assert "ORBITA" in prompt
    assert "video" in prompt.casefold()


def test_prompt_nao_carrega_segredo():
    prompt = montar_prompt_social(base=None)
    for segredo in ("TELEGRAM_BOT_TOKEN", "DISCORD_WEBHOOK_URL", "META_ACCESS_TOKEN", "token="):
        assert segredo.casefold() not in prompt.casefold()


# ===== Fluxo: geração =====


@pytest.mark.asyncio
async def test_gera_video_e_salva_rascunho(repository, tmp_path):
    servico = _servico(repository, tmp_path, [PROPOSTA_GANCHOS, _video_payload()])
    resultado = await servico.gerar(formato=FORMATO_VIDEO)

    assert resultado.status == STATUS_RASCUNHO
    assert resultado.formato == FORMATO_VIDEO
    assert len(resultado.ganchos) == 3
    assert resultado.id


@pytest.mark.asyncio
async def test_gera_com_tema_padrao_quando_nao_informado(repository, tmp_path):
    servico = _servico(repository, tmp_path, [PROPOSTA_GANCHOS, _video_payload()])
    resultado = await servico.gerar(formato=FORMATO_VIDEO)
    assert resultado.tema == TEMA_PADRAO


@pytest.mark.asyncio
async def test_tema_informado_e_usado(repository, tmp_path):
    servico = _servico(repository, tmp_path, [_video_payload(tema="Meu tema")])
    resultado = await servico.gerar(formato=FORMATO_VIDEO, tema="Meu tema")
    assert resultado.tema == "Meu tema"


@pytest.mark.asyncio
async def test_sem_tema_gera_3_ganchos_e_desenvolve_o_melhor(repository, tmp_path):
    client = ClienteOllamaFalso([PROPOSTA_GANCHOS, _video_payload()])
    servico = SocialMediaService(
        repository=repository,
        client=client,
        reports_dir=tmp_path / "relatorios" / "social_media",
        model="qwen3:8b",
    )
    resultado = await servico.gerar(formato=FORMATO_VIDEO)
    # O primeiro turno pede 3 ganchos/temas; o segundo desenvolve.
    assert len(client.chamadas) == 2
    assert client.chamadas[0]["json_schema"]["required"] == ["ganchos", "tema_escolhido"]
    assert resultado.status == STATUS_RASCUNHO


@pytest.mark.asyncio
async def test_usa_o_cliente_ollama_existente(repository, tmp_path):
    client = ClienteOllamaFalso([PROPOSTA_GANCHOS, _video_payload()])
    servico = SocialMediaService(
        repository=repository,
        client=client,
        reports_dir=tmp_path / "relatorios" / "social_media",
        model="qwen3:8b",
    )
    await servico.gerar(formato=FORMATO_VIDEO)
    assert client.chamadas
    assert client.chamadas[0]["model"] == "qwen3:8b"
    assert client.chamadas[0]["json_schema"]


@pytest.mark.asyncio
async def test_formato_carrossel_e_legenda(repository, tmp_path):
    carrossel = {
        "tema": TEMA_PADRAO,
        "formato": FORMATO_CARROSSEL,
        "slides": [
            {"titulo": f"Slide {i}", "corpo": "Uma linha.\nDuas linhas."} for i in range(4)
        ] + [{"titulo": "Pare de perder venda", "corpo": "Comenta ORBITA. {link} na bio."}],
        "hashtags": ["#vsl", "#pixel", "#eduzz"],
    }
    legenda = {
        "tema": TEMA_PADRAO,
        "formato": FORMATO_LEGENDA,
        "headline": "Seu pixel não vê a venda.",
        "corpo": "Primeira frase. Segunda frase.",
        "hashtags": ["#vsl", "#pixel", "#eduzz"],
    }
    servico = _servico(repository, tmp_path, [carrossel, legenda])
    resultado_carrossel = await servico.gerar(formato=FORMATO_CARROSSEL, tema=TEMA_PADRAO)
    resultado_legenda = await servico.gerar(formato=FORMATO_LEGENDA, tema=TEMA_PADRAO)
    assert resultado_carrossel.formato == FORMATO_CARROSSEL
    assert resultado_legenda.formato == FORMATO_LEGENDA


# ===== Fluxo: validação e regeneração =====


@pytest.mark.asyncio
async def test_resposta_invalida_do_esquema_e_rejeitada(repository, tmp_path):
    servico = _servico(repository, tmp_path, [{"formato": "video", "tema": "x"}])
    with pytest.raises(Exception):
        await servico.gerar(formato=FORMATO_VIDEO, tema=TEMA_PADRAO)


@pytest.mark.asyncio
async def test_bloqueio_aciona_regeneracao(repository, tmp_path):
    client = ClienteOllamaFalso([_video_payload(cta="Zero recuperação automática."), _video_payload()])
    servico = SocialMediaService(
        repository=repository,
        client=client,
        reports_dir=tmp_path / "relatorios" / "social_media",
        model="qwen3:8b",
    )
    resultado = await servico.gerar(formato=FORMATO_VIDEO, tema=TEMA_PADRAO)
    assert len(client.chamadas) >= 2
    assert resultado.status == STATUS_RASCUNHO
    assert not any(achado.nivel == "bloqueia" for achado in resultado.avisos)


@pytest.mark.asyncio
async def test_achados_sao_passados_como_correcao(repository, tmp_path):
    client = ClienteOllamaFalso([_video_payload(cta="Zero recuperação automática."), _video_payload()])
    servico = SocialMediaService(
        repository=repository,
        client=client,
        reports_dir=tmp_path / "relatorios" / "social_media",
        model="qwen3:8b",
    )
    await servico.gerar(formato=FORMATO_VIDEO, tema=TEMA_PADRAO)
    mensagens = " ".join(m["content"] for m in client.chamadas[-1]["messages"])
    assert "Zero" in mensagens or "zero" in mensagens


@pytest.mark.asyncio
async def test_persiste_bloqueio_apos_2_regeneracoes(repository, tmp_path):
    client = ClienteOllamaFalso(
        [
            _video_payload(cta="Zero recuperação automática."),
            _video_payload(cta="Zero recuperação automática."),
            _video_payload(cta="Zero recuperação automática."),
        ]
    )
    servico = SocialMediaService(
        repository=repository,
        client=client,
        reports_dir=tmp_path / "relatorios" / "social_media",
        model="qwen3:8b",
    )
    resultado = await servico.gerar(formato=FORMATO_VIDEO, tema=TEMA_PADRAO)
    # 1 geração + 2 regenerações = 3 chamadas.
    assert len(client.chamadas) == 3
    assert resultado.status == STATUS_RASCUNHO
    assert any(achado.nivel == "bloqueia" for achado in resultado.avisos)


@pytest.mark.asyncio
async def test_aviso_e_guardado_no_item(repository, tmp_path):
    payload = _video_payload(cta="event_id dedupado. Comenta ORBITA")
    servico = _servico(repository, tmp_path, [payload])
    resultado = await servico.gerar(formato=FORMATO_VIDEO, tema=TEMA_PADRAO)
    assert any(achado.nivel == "aviso" for achado in resultado.avisos)


# ===== Fluxo: persistência e relatórios =====


@pytest.mark.asyncio
async def test_salva_no_sqlite(repository, tmp_path):
    servico = _servico(repository, tmp_path, [_video_payload()])
    resultado = await servico.gerar(formato=FORMATO_VIDEO, tema=TEMA_PADRAO)
    salvos = repository.list_social_media_items()
    assert len(salvos) == 1
    assert salvos[0].id == resultado.id
    assert salvos[0].formato == FORMATO_VIDEO


@pytest.mark.asyncio
async def test_exporta_md_e_json_em_relatorios_social_media(repository, tmp_path):
    servico = _servico(repository, tmp_path, [_video_payload()])
    resultado = await servico.gerar(formato=FORMATO_VIDEO, tema=TEMA_PADRAO)

    destino = tmp_path / "relatorios" / "social_media"
    arquivos = list(destino.glob("*.md"))
    jsons = list(destino.glob("*.json"))
    assert arquivos, "sem relatório Markdown"
    assert jsons, "sem relatório JSON"

    conteudo = arquivos[0].read_text(encoding="utf-8")
    assert resultado.cta in conteudo or "ORBITA" in conteudo


@pytest.mark.asyncio
async def test_relatorio_mostra_revisar_antes_de_publicar_quando_ha_avisos(repository, tmp_path):
    servico = _servico(repository, tmp_path, [_video_payload(cta="event_id dedupado. Comenta ORBITA")])
    await servico.gerar(formato=FORMATO_VIDEO, tema=TEMA_PADRAO)
    destino = tmp_path / "relatorios" / "social_media"
    conteudo = destino.joinpath(sorted(p.name for p in destino.glob("*.md"))[0]).read_text(encoding="utf-8")
    assert "Revisar antes de publicar" in conteudo


@pytest.mark.asyncio
async def test_relatorio_sem_avisos_nao_tem_aviso_de_revisao(repository, tmp_path):
    servico = _servico(repository, tmp_path, [_video_payload()])
    await servico.gerar(formato=FORMATO_VIDEO, tema=TEMA_PADRAO)
    destino = tmp_path / "relatorios" / "social_media"
    conteudo = destino.joinpath(sorted(p.name for p in destino.glob("*.md"))[0]).read_text(encoding="utf-8")
    assert "Revisar antes de publicar" not in conteudo


# ===== Fluxo: aprovação =====


@pytest.mark.asyncio
async def test_rascunho_precisa_de_aprovacao_humana(repository, tmp_path):
    servico = _servico(repository, tmp_path, [_video_payload()])
    resultado = await servico.gerar(formato=FORMATO_VIDEO, tema=TEMA_PADRAO)
    assert resultado.status == STATUS_RASCUNHO
    assert servico.pode_entrar_na_fila(resultado.id) is False


@pytest.mark.asyncio
async def test_aprovacao_humana_muda_para_aprovado(repository, tmp_path):
    servico = _servico(repository, tmp_path, [_video_payload()])
    resultado = await servico.gerar(formato=FORMATO_VIDEO, tema=TEMA_PADRAO)
    servico.aprovar(resultado.id)
    assert servico.obter(resultado.id).status == STATUS_APROVADO
    assert servico.pode_entrar_na_fila(resultado.id) is True


@pytest.mark.asyncio
async def test_item_com_bloqueio_nunca_entra_na_fila(repository, tmp_path):
    client = ClienteOllamaFalso(
        [
            _video_payload(cta="Zero recuperação automática."),
            _video_payload(cta="Zero recuperação automática."),
            _video_payload(cta="Zero recuperação automática."),
        ]
    )
    servico = SocialMediaService(
        repository=repository,
        client=client,
        reports_dir=tmp_path / "relatorios" / "social_media",
        model="qwen3:8b",
    )
    resultado = await servico.gerar(formato=FORMATO_VIDEO, tema=TEMA_PADRAO)
    servico.aprovar(resultado.id)
    assert servico.pode_entrar_na_fila(resultado.id) is False


# ===== Registro no escritório =====


def test_agente_social_esta_registrado_no_escritorio():
    from escritorio.orquestrador.agents import AGENT_DEFINITIONS

    ids = {item["id"] for item in AGENT_DEFINITIONS}
    assert "social" in ids


def test_agente_social_tem_posto_no_escritorio():
    from escritorio.orquestrador.agents import AGENT_POSITIONS

    assert "social" in AGENT_POSITIONS
    x, y = AGENT_POSITIONS["social"]
    assert 40 <= x <= 860
    assert 80 <= y <= 600


def test_agente_social_nao_e_do_nucleo():
    from escritorio.orquestrador.agents import NUCLEO

    assert "social" not in NUCLEO


# ===== Módulo sem rede =====


@pytest.mark.asyncio
async def test_modulo_funciona_sem_rede(repository, tmp_path):
    servico = _servico(repository, tmp_path, [PROPOSTA_GANCHOS, _video_payload()])
    resultado = await servico.gerar(formato=FORMATO_VIDEO)
    assert resultado.id
    assert servico.status()["total"] == 1


def test_json_do_item_e_serializavel(repository, tmp_path):
    import asyncio

    servico = _servico(repository, tmp_path, [PROPOSTA_GANCHOS, _video_payload()])
    resultado = asyncio.run(servico.gerar(formato=FORMATO_VIDEO))
    payload = json.dumps(resultado.to_dict(), ensure_ascii=False)
    assert "ORBITA" in payload


# ===== Comando de exemplo =====


def test_comando_de_exemplo_esta_disponivel():
    from escritorio.agentes_reais.social_media import main

    assert callable(main)


def test_comando_aceita_formato_e_tema():
    import inspect

    from escritorio.agentes_reais.social_media import FORMATOS_VALIDOS

    fonte = inspect.getsource(__import__("escritorio.agentes_reais.social_media", fromlist=["_main"]))
    assert "--formato" in fonte
    assert "--tema" in fonte
    assert FORMATO_VIDEO in FORMATOS_VALIDOS
