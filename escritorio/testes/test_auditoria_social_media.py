"""Auditoria do código novo do agente Social Media (PASSO 4 e PASSO 5).

Cada teste aqui reproduz um problema **real** encontrado na auditoria, antes
da correção. As classes de problema cobertas:

1. Segredo em log ou no prompt do LLM.
2. Caminho de arquivo inseguro.
3. Publicação possível sem passar pelo linter.
4. Publicação duplicada.
5. Kill switch ignorado.
6. Divulgação de afiliado burlável.
7. Regex do linter que erra por acento ou maiúscula.

Nenhuma chamada de rede: o conector é sempre o falso.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from escritorio.agentes_reais.social_media import ItemSocialMedia
from escritorio.ia.linter_social import LinterCompliance, linter_texto
from escritorio.ia.prompts_social import montar_prompt_social
from escritorio.ia.schemas_social import Divulgacao
from escritorio.publicacao.config import MODO_AUTOMATICO, ConfigPublicacao, ContaPublicacao
from escritorio.publicacao.conectores import REDE_INSTAGRAM, ConectorFalso
from escritorio.publicacao.log import LogPublicacao, redigir_segredos
from escritorio.publicacao.servico import (
    ESTADO_ENVIADO,
    ESTADO_FALHOU,
    ServicoPublicacao,
)

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


# ===== Fakes =====


def _servico(
    tmp_path: Path,
    *,
    conector: ConectorFalso | None = None,
    log: LogPublicacao | None = None,
    relogio: Any = None,
    modo: str = MODO_AUTOMATICO,
) -> tuple[ServicoPublicacao, ConectorFalso, LogPublicacao]:
    conector = conector or ConectorFalso(rede=REDE_INSTAGRAM)
    log = log or LogPublicacao(tmp_path / "publicacoes.jsonl")
    config = ConfigPublicacao(
        modo_padrao=modo,
        dry_run=False,
        conector_padrao=REDE_INSTAGRAM,
        contas=[
            ContaPublicacao(
                nome="conta_principal",
                rede=REDE_INSTAGRAM,
                modo=modo,
                auto_confirmado=modo == MODO_AUTOMATICO,
                max_por_dia=50,
                intervalo_min_min=0,
                janela="00:00-23:59",
            )
        ],
    )
    servico = ServicoPublicacao(
        repository=None,
        config=config,
        conector=conector,
        log=log,
        relogio=relogio or (lambda: 1_700_000_000.0),
    )
    return servico, conector, log


def _item(
    *,
    item_id: str = "sm-audit",
    formato: str = "legenda",
    conteudo: dict[str, Any] | None = None,
    midia_path: str | None = None,
    eh_afiliado: bool = False,
    status: str = "aprovado",
    avisos: list[Any] | None = None,
) -> ItemSocialMedia:
    if conteudo is None:
        conteudo = {
            "tema": "Tema",
            "formato": formato,
            "headline": "Seu pixel não vê a venda.",
            "corpo": "A VSL roda na Fuzenix. A Órbita (Eduzz) cuida da venda.",
            "hashtags": ["#vsl", "#pixel", "#eduzz"],
        }
    return ItemSocialMedia(
        id=item_id,
        formato=formato,
        tema="Tema",
        status=status,
        eh_afiliado=eh_afiliado,
        palavra_cta="ORBITA",
        link="link da bio",
        midia_path=midia_path,
        avisos=avisos or [],
        conteudo=conteudo,
    )


def _video(visual: str, **kwargs) -> ItemSocialMedia:
    return _item(
        formato="video",
        conteudo={
            "tema": "Tema",
            "formato": "video",
            "ganchos": ["Gancho limpo sobre VSL e pixel."],
            "blocos": [
                {"tempo": "0-3s", "fala": "Fala limpa sobre o funil.", "visual": visual},
            ],
            "cta": "Comenta ORBITA que te mando o passo a passo.",
            "hashtags": ["#vsl", "#pixel", "#eduzz"],
            "duracao_s": 45,
        },
        **kwargs,
    )


# ===== 1. Segredo no prompt do LLM =====


def test_link_com_token_nao_vai_para_o_prompt_do_llm():
    """Link com token de rastreamento não pode entrar no prompt."""
    prompt = montar_prompt_social(
        base=None,
        tema="Tema",
        formato="video",
        link="https://exemplo.com/r?token=EAAB-SECRETO-123&sig=abc",
    )
    assert "EAAB-SECRETO-123" not in prompt
    assert "sig=abc" not in prompt


def test_tema_com_credencial_nao_vai_para_o_prompt_do_llm():
    prompt = montar_prompt_social(
        base=None,
        tema="campanha access_token=abc123def456",
        formato="video",
    )
    assert "abc123def456" not in prompt


def test_prompt_ainda_carrega_o_link_sanitizado():
    """O link continua no prompt, mas sem a credencial."""
    prompt = montar_prompt_social(
        base=None,
        tema="Tema",
        formato="video",
        link="https://exemplo.com/r?token=EAAB-SECRETO-123",
    )
    assert "exemplo.com" in prompt
    assert "EAAB-SECRETO-123" not in prompt


# ===== 2. Segredo no log =====


def test_log_nao_grava_caminho_local_com_nome_do_dono(tmp_path):
    """O caminho da mídia não pode vazar para o log."""
    servico, conector, log = _servico(tmp_path)
    item = _video(
        "visual limpo",
        midia_path="C:/Users/Dono/Segredos/acesso-token-minha-conta.mp4",
    )
    import asyncio

    asyncio.run(servico.publicar_item(item, conta="conta_principal"))
    texto = log.ler()
    assert "C:/Users/Dono" not in texto
    assert "acesso-token" not in texto


def test_motivo_da_midia_nao_ecoa_o_caminho_completo(tmp_path):
    servico, conector, log = _servico(tmp_path)
    item = _video(
        "visual limpo",
        midia_path="C:/Users/Dono/Segredos/video.mp4",
    )
    import asyncio

    resultado = asyncio.run(servico.publicar_item(item, conta="conta_principal"))
    assert resultado.estado == ESTADO_FALHOU
    assert "C:/Users/Dono" not in resultado.motivo
    assert "midia" in resultado.motivo.lower() or "mídia" in resultado.motivo.lower()


def test_redigir_segredos_cobre_credencial_em_url():
    texto = "acesse https://exemplo.com?access_token=EAAB-SECRETO-1234567890"
    limpo = redigir_segredos(texto)
    assert "EAAB-SECRETO" not in limpo


def test_relatorio_nao_carrega_credencial_do_link(repository, tmp_path):
    """O relatório em disco não pode carregar o token do link."""
    from escritorio.agentes_reais.social_media import SocialMediaService

    class ClienteFalso:
        async def chat_json_livre(self, model, messages, *, json_schema, max_attempts=2):
            return {
                "tema": "T",
                "formato": "legenda",
                "headline": "H",
                "corpo": "C",
                "hashtags": ["#a", "#b", "#c"],
            }

    destino = tmp_path / "relatorios"
    servico = SocialMediaService(
        repository=repository,
        client=ClienteFalso(),
        reports_dir=destino,
        model="fake",
    )
    item = _item(item_id="sm-rel")
    item.link = "https://exemplo.com/r?token=EAAB-SECRETO-1234567890"

    servico._salvar(item)
    escrito = "".join(
        caminho.read_text(encoding="utf-8") for caminho in destino.iterdir()
    )
    assert "EAAB-SECRETO" not in escrito
    assert "exemplo.com" in escrito


# ===== 3. Caminho de arquivo inseguro =====


def test_relatorio_nao_sai_da_pasta_de_relatorios(tmp_path):
    """Um id com travessia de caminho não pode escrever fora da pasta."""
    from escritorio.agentes_reais.social_media import SocialMediaService

    class ClienteFalso:
        async def chat_json_livre(self, model, messages, *, json_schema, max_attempts=2):
            return {
                "tema": "T",
                "formato": "legenda",
                "headline": "H",
                "corpo": "C",
                "hashtags": ["#a", "#b", "#c"],
            }

    destino = tmp_path / "relatorios"
    servico = SocialMediaService(
        repository=None,
        client=ClienteFalso(),
        reports_dir=destino,
        model="fake",
    )
    item = _item(item_id="../../../../tmp/EVASAO")
    item.id = "../../../../tmp/EVASAO"

    # O salvamento não pode escapar da pasta de relatórios.
    try:
        servico._salvar(item)
    except Exception:
        pass

    escapados = list(tmp_path.parent.glob("EVASAO*")) + list(Path("/tmp").glob("EVASAO*"))
    assert not escapados, f"arquivo escapou da pasta: {escapados}"


def test_id_com_barra_e_recusado_antes_de_escrever(tmp_path):
    from escritorio.agentes_reais.social_media import SocialMediaService

    class ClienteFalso:
        async def chat_json_livre(self, model, messages, *, json_schema, max_attempts=2):
            return {}

    servico = SocialMediaService(
        repository=None,
        client=ClienteFalso(),
        reports_dir=tmp_path / "relatorios",
        model="fake",
    )
    item = _item(item_id="ok")
    item.id = "../fuga"
    with pytest.raises(ValueError):
        servico._salvar(item)


# ===== 4. Publicação sem passar pelo linter =====


def test_visual_do_video_e_lintado_antes_de_publicar(tmp_path):
    """O texto que aparece na tela (visual) também passa pelo linter."""
    servico, conector, log = _servico(tmp_path)
    item = _video("Zero recuperação automática. Prometo resultado garantido.")

    import asyncio

    resultado = asyncio.run(servico.publicar_item(item, conta="conta_principal"))
    assert resultado.estado != ESTADO_ENVIADO
    assert conector.chamadas == 0


def test_visual_do_video_e_publicado(tmp_path):
    """O visual também vai junto no texto publicado."""
    midia = tmp_path / "video.mp4"
    midia.write_bytes(b"conteudo")
    servico, conector, log = _servico(tmp_path)
    item = _video("[tela: evento zerado]", midia_path=str(midia))

    import asyncio

    resultado = asyncio.run(servico.publicar_item(item, conta="conta_principal"))
    assert resultado.estado == ESTADO_ENVIADO
    assert "[tela: evento zerado]" in conector.ultimo_item.texto_publicavel


def test_item_com_bloqueio_no_avisos_nao_publica(tmp_path):
    """Achado gravado no item vale mesmo se o linter não repetir."""
    from escritorio.ia.linter_social import NIVEL_BLOQUEIA, Achado

    servico, conector, log = _servico(tmp_path)
    item = _item(
        avisos=[
            Achado(
                nivel=NIVEL_BLOQUEIA,
                regra="absoluto",
                trecho="Zero recuperação automática.",
                mensagem="Absoluto não permitido.",
            )
        ]
    )

    import asyncio

    resultado = asyncio.run(servico.publicar_item(item, conta="conta_principal"))
    assert resultado.estado != ESTADO_ENVIADO
    assert conector.chamadas == 0


# ===== 5. Publicação duplicada =====


def test_idempotencia_sobrevive_a_reinicio_do_servico(tmp_path):
    """Reiniciar o serviço não pode republicar o que já foi publicado."""
    log = LogPublicacao(tmp_path / "publicacoes.jsonl")

    servico, conector, log = _servico(tmp_path, log=log)
    item = _item(item_id="sm-persistido")

    import asyncio

    primeiro = asyncio.run(servico.publicar_item(item, conta="conta_principal"))
    assert primeiro.estado == ESTADO_ENVIADO
    assert conector.chamadas == 1

    # Serviço novo, mesmo log: o registro anterior precisa ser respeitado.
    conector2 = ConectorFalso(rede=REDE_INSTAGRAM)
    servico2, conector2, _ = _servico(tmp_path, conector=conector2, log=log)
    segundo = asyncio.run(servico2.publicar_item(item, conta="conta_principal"))
    assert segundo.estado != ESTADO_ENVIADO
    assert conector2.chamadas == 0


def test_log_permite_reconstruir_o_registro_de_idempotencia(tmp_path):
    log = LogPublicacao(tmp_path / "publicacoes.jsonl")
    servico, conector, _ = _servico(tmp_path, log=log)
    item = _item(item_id="sm-reconstr")

    import asyncio

    asyncio.run(servico.publicar_item(item, conta="conta_principal"))
    usados = log.id_publicacoes_usadas()
    assert usados
    assert any(registro.get("id_publicacao") in usados for registro in log.registros())


# ===== 6. Kill switch ignorado =====


def test_kill_switch_para_o_envio_dentro_da_fila(tmp_path):
    """O kill switch é conferido no momento do envio, não só no início."""
    caminho = tmp_path / "PARAR_PUBLICACAO"
    servico, conector, log = _servico(tmp_path, modo="manual")
    servico.definir_kill_switch(caminho)

    item = _item(item_id="sm-ks")

    import asyncio

    pendente = asyncio.run(servico.publicar_item(item, conta="conta_principal"))
    # Em modo manual o item fica na fila, sem tocar no conector.
    assert conector.chamadas == 0
    # O kill switch liga depois de o item entrar na fila.
    caminho.write_text("parar", encoding="utf-8")

    resultado = asyncio.run(servico.confirmar(pendente.id))
    assert resultado.estado != ESTADO_ENVIADO
    assert conector.chamadas == 0


def test_kill_switch_para_o_envio_ja_agendado(tmp_path):
    """O kill switch é conferido no ponto da chamada, não só na entrada."""
    caminho = tmp_path / "PARAR_PUBLICACAO"
    servico, conector, log = _servico(tmp_path, modo="manual")
    servico.definir_kill_switch(caminho)

    item = _item(item_id="sm-ks-fila")

    import asyncio

    pendente = asyncio.run(servico.publicar_item(item, conta="conta_principal"))
    assert pendente.estado != ESTADO_ENVIADO
    assert conector.chamadas == 0
    # Liga o kill switch: a fila não pode mais mandar nada.
    caminho.write_text("parar", encoding="utf-8")
    resultado = asyncio.run(servico.confirmar(pendente.id))
    assert resultado.estado != ESTADO_ENVIADO
    assert conector.chamadas == 0
    assert "parada" in resultado.motivo.lower() or "kill switch" in resultado.motivo.lower()


def test_kill_switch_para_a_retentativa(tmp_path):
    """A retentativa também respeita o kill switch."""
    caminho = tmp_path / "PARAR_PUBLICACAO"
    agora = {"t": 1_700_000_000.0}
    conector = ConectorFalso(rede=REDE_INSTAGRAM, falhar=True, mensagem="rede fora")
    servico, conector, log = _servico(tmp_path, conector=conector, relogio=lambda: agora["t"])
    servico.definir_kill_switch(caminho)

    item = _item(item_id="sm-ks-retry")

    import asyncio

    asyncio.run(servico.publicar_item(item, conta="conta_principal"))
    caminho.write_text("parar", encoding="utf-8")
    agora["t"] += 120
    saida = asyncio.run(servico.reprocessar_fila())
    assert conector.chamadas == 1
    assert all(resultado.estado != ESTADO_ENVIADO for resultado in saida)


# ===== 7. Divulgação de afiliado burlável =====


def test_divulgacao_precisa_ser_hashtag_real():
    """'#publi' dentro de outra palavra não vale como divulgação."""
    assert Divulgacao.detectado("#publi") is True
    assert Divulgacao.detectado("#publicidade") is False
    assert Divulgacao.detectado("publi") is False
    assert Divulgacao.detectado("#publi_ok") is False


def test_afiliado_com_divulgacao_fora_do_texto_publicado_nao_publica(tmp_path):
    """A divulgação precisa estar no texto que vai ao ar."""
    servico, conector, log = _servico(tmp_path)
    item = _item(eh_afiliado=True)
    # A divulgação está no 'tema', que NÃO vai para o texto publicado.
    item.conteudo["tema"] = "Link de afiliado"
    item.conteudo["corpo"] = "A VSL roda na Fuzenix. A Órbita (Eduzz) cuida da venda."

    import asyncio

    resultado = asyncio.run(servico.publicar_item(item, conta="conta_principal"))
    assert resultado.estado != ESTADO_ENVIADO
    assert conector.chamadas == 0


def test_afiliado_com_divulgacao_no_texto_publicado_publica(tmp_path):
    servico, conector, log = _servico(tmp_path)
    item = _item(eh_afiliado=True)
    item.conteudo["corpo"] = "Link de afiliado. A VSL roda na Fuzenix."

    import asyncio

    resultado = asyncio.run(servico.publicar_item(item, conta="conta_principal"))
    assert resultado.estado == ESTADO_ENVIADO
    assert conector.chamadas == 1


# ===== 8. Regex do linter: acento e maiúscula =====


def test_linter_bloqueia_absoluto_com_caixa_alta_e_acento():
    for texto in (
        "ZERO recuperação automática.",
        "Zero recuperação automática.",
        "Impossível falhar.",
        "IMPOSSIVEL falhar.",
    ):
        achados = linter_texto(texto)
        assert any(achado.nivel == "bloqueia" for achado in achados), texto


def test_linter_bloqueia_promessa_com_acento_e_caixa():
    for texto in (
        "Prometo resultado garantido.",
        "PROMETO RESULTADO GARANTIDO.",
        "Sem risco de perder venda.",
    ):
        achados = linter_texto(texto)
        assert any(achado.nivel == "bloqueia" for achado in achados), texto


def test_linter_nao_confunde_zerar_com_zero():
    """'zerou', 'zerado' e 'zerocópia' não são o absoluto 'zero'."""
    for texto in (
        "Ele zerou o contador de visitas.",
        "Dado zerado no painel.",
        "zerocópia de pasta.",
        "Zeroing the counter.",
    ):
        achados = linter_texto(texto)
        assert not any(
            achado.nivel == "bloqueia" and achado.regra == "absoluto" for achado in achados
        ), texto


def test_linter_nao_confunde_gerar_com_garantido():
    for texto in ("Vou gerar um relatório.", "Relatório gerado."):
        achados = linter_texto(texto)
        assert not any(
            achado.nivel == "bloqueia" and achado.regra == "promessa" for achado in achados
        ), texto


def test_linter_conta_hashtag_com_certeza_e_ignora_o_que_nao_e_hashtag():
    """'US#100' não é hashtag; '#vsl' é."""
    achados = linter_texto("Preço R#10 mas isso nao e hashtag.")
    assert not any(achado.regra == "hashtags_fora_do_limite" for achado in achados)


def test_linter_avisa_integracao_com_caixa_e_acento():
    linter = LinterCompliance(integracao_confirmada=False)
    for texto in (
        "Quando os dois se falam, o evento Purchase sai no tempo certo",
        "QUANDO OS DOIS SE FALAM, tudo certo",
        "Conecta com a Eduzz",
        "conecta com a eduzz",
    ):
        achados = linter.lintar(texto)
        assert any(achado.regra == "integracao_nao_confirmada" for achado in achados), texto


def test_linter_fica_mudo_quando_a_integracao_e_confirmada():
    linter = LinterCompliance(integracao_confirmada=True)
    achados = linter.lintar("Quando os dois se falam, o evento Purchase sai no tempo certo")
    assert not any(achado.regra == "integracao_nao_confirmada" for achado in achados)
