"""PASSO 2 — Esquemas de saída do agente Social Media.

Testes offline, sem rede. Cada limite da especificação tem um caso válido e
um caso inválido. A divulgação de afiliado é exigida quando ``eh_afiliado``
é verdadeiro.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from escritorio.ia.schemas_social import (
    STATUS_APROVADO,
    STATUS_RASCUNHO,
    STATUS_REJEITADO,
    BlocoVideo,
    Carrossel,
    Divulgacao,
    Legenda,
    Slide,
    VideoCurto,
)

HASHTAGS_OK = ["#infoprodutor", "#vsl", "#pixel", "#eduzz"]
HASHTAGS_3 = ["#vsl", "#pixel", "#eduzz"]
HASHTAGS_5 = ["#vsl", "#pixel", "#eduzz", "#fuzenix", "#caapi"]


def _video(**kwargs) -> dict:
    dados = {
        "tema": "Conectar VSL e rastreamento da Fuzenix com a Eduzz",
        "formato": "video",
        "ganchos": [
            "Seu pixel não dispara no momento da compra.",
            "Três ferramentas, duas assinaturas, um buraco no funil.",
            "A VSL roda na Fuzenix. A venda cai na Eduzz.",
        ],
        "blocos": [
            {"tempo": "0-3s", "fala": "Seu pixel não dispara na compra.", "visual": "[tela: evento zerado]"},
            {"tempo": "12-30s", "fala": "A Fuzenix cuida da conversão.", "visual": "[demo do painel]"},
            {"tempo": "38-45s", "fala": "Comenta ORBITA que te mando o passo a passo.", "visual": "[seta pro link]"},
        ],
        "cta": "Comenta ORBITA que te mando o passo a passo.",
        "hashtags": list(HASHTAGS_OK),
        "duracao_s": 45,
    }
    dados.update(kwargs)
    return dados


def _carrossel(**kwargs) -> dict:
    dados = {
        "tema": "Conectar VSL e rastreamento da Fuzenix com a Eduzz",
        "formato": "carrossel",
        "slides": [
            {"titulo": "Seu pixel não vê a venda", "corpo": "VSL na Fuzenix.\nCheckout na Eduzz.\nO evento some."},
            {"titulo": "O buraco custa caro", "corpo": "CPA inflado.\nLookalike fraco."},
            {"titulo": "Fuzenix = conversão", "corpo": "Player VSL interativo.\nFunil com IA.\nPixel + CAPI."},
            {"titulo": "Órbita = venda", "corpo": "Checkout.\nPagamento.\nAfiliados."},
            {"titulo": "Pare de perder venda", "corpo": "Comenta ORBITA.\n{link} na bio."},
        ],
        "hashtags": list(HASHTAGS_OK),
    }
    dados.update(kwargs)
    return dados


def _legenda(**kwargs) -> dict:
    dados = {
        "tema": "Conectar VSL e rastreamento da Fuzenix com a Eduzz",
        "formato": "legenda",
        "headline": "Seu pixel não vê a venda.",
        "corpo": "Você roda VSL na Fuzenix. O cliente compra na Eduzz (Órbita).\n\nComenta ORBITA que te mando o passo a passo.",
        "hashtags": list(HASHTAGS_OK),
    }
    dados.update(kwargs)
    return dados


# ===== Campos comuns =====


def test_campos_comuns_tem_padroes():
    video = VideoCurto(**_video())
    assert video.palavra_cta == "ORBITA"
    assert video.link == "link da bio"
    assert video.eh_afiliado is False
    assert video.status == STATUS_RASCUNHO
    assert video.avisos == []
    assert video.midia_path is None


def test_status_invalido_rejeitado():
    with pytest.raises(ValidationError):
        VideoCurto(**_video(status="publicado"))


@pytest.mark.parametrize("status", [STATUS_RASCUNHO, STATUS_APROVADO, STATUS_REJEITADO])
def test_status_validos_aceitos(status):
    assert VideoCurto(**_video(status=status)).status == status


def test_avisos_e_lista_de_textos():
    video = VideoCurto(**_video(avisos=["fato fora da base"]))
    assert video.avisos == ["fato fora da base"]


def test_midia_path_opcional_pode_ser_preenchido():
    video = VideoCurto(**_video(midia_path="dados/media/roteiro.mp4"))
    assert video.midia_path == "dados/media/roteiro.mp4"


def test_afiliado_sem_divulgacao_rejeitado():
    with pytest.raises(ValidationError) as exc:
        VideoCurto(**_video(eh_afiliado=True))
    assert "divulga" in str(exc.value).lower()


def test_afiliado_com_publi_aceito():
    video = VideoCurto(**_video(eh_afiliado=True, hashtags=["#publi", *HASHTAGS_3]))
    assert video.eh_afiliado is True


def test_afiliado_com_link_de_afiliado_aceito():
    video = VideoCurto(**_video(eh_afiliado=True, cta="Link de afiliado: {link}"))
    assert video.eh_afiliado is True


def test_carrossel_afiliado_sem_divulgacao_rejeitado():
    with pytest.raises(ValidationError):
        Carrossel(**_carrossel(eh_afiliado=True))


def test_legenda_afiliada_sem_divulgacao_rejeitada():
    with pytest.raises(ValidationError):
        Legenda(**_legenda(eh_afiliado=True))


# ===== VideoCurto =====


def test_video_valido():
    video = VideoCurto(**_video())
    assert len(video.ganchos) == 3
    assert video.duracao_s == 45


@pytest.mark.parametrize("quantidade", [0, 1, 2, 4, 5])
def test_video_ganchos_demais_de_3_rejeitado(quantidade):
    ganchos = [f"Gancho {indice}" for indice in range(quantidade)]
    with pytest.raises(ValidationError):
        VideoCurto(**_video(ganchos=ganchos))


def test_video_gancho_vazio_rejeitado():
    with pytest.raises(ValidationError):
        VideoCurto(**_video(ganchos=["", "B", "C"]))


def test_video_bloco_exige_tempo_fala_e_visual():
    with pytest.raises(ValidationError):
        VideoCurto(**_video(blocos=[{"tempo": "0-3s", "fala": "Só fala"}]))


def test_video_bloco_completo_aceito():
    video = VideoCurto(**_video())
    assert isinstance(video.blocos[0], BlocoVideo)
    assert video.blocos[0].tempo == "0-3s"
    assert video.blocos[0].visual.startswith("[")


def test_video_blocos_vazios_rejeitado():
    with pytest.raises(ValidationError):
        VideoCurto(**_video(blocos=[]))


def test_video_cta_vazio_rejeitado():
    with pytest.raises(ValidationError):
        VideoCurto(**_video(cta=""))


@pytest.mark.parametrize("duracao", [29, 61, 0, -10])
def test_video_duracao_fora_de_30_a_60_rejeitada(duracao):
    with pytest.raises(ValidationError):
        VideoCurto(**_video(duracao_s=duracao))


@pytest.mark.parametrize("duracao", [30, 45, 60])
def test_video_duracao_valida_aceita(duracao):
    assert VideoCurto(**_video(duracao_s=duracao)).duracao_s == duracao


@pytest.mark.parametrize("hashtags", [HASHTAGS_3, HASHTAGS_4 := HASHTAGS_OK, HASHTAGS_5])
def test_video_hashtags_validas_aceitas(hashtags):
    assert len(VideoCurto(**_video(hashtags=list(hashtags))).hashtags) in (3, 4, 5)


@pytest.mark.parametrize("quantidade", [0, 2, 6, 7])
def test_video_hashtags_fora_de_3_a_5_rejeitadas(quantidade):
    hashtags = [f"#tag{indice}" for indice in range(quantidade)]
    with pytest.raises(ValidationError):
        VideoCurto(**_video(hashtags=hashtags))


# ===== Carrossel =====


def test_carrossel_valido():
    carrossel = Carrossel(**_carrossel())
    assert len(carrossel.slides) == 5
    assert isinstance(carrossel.slides[0], Slide)


@pytest.mark.parametrize("quantidade", [4, 9, 12])
def test_carrossel_slides_fora_de_5_a_8_rejeitado(quantidade):
    slides = [
        {"titulo": f"Slide {indice}", "corpo": "Uma linha.\nDuas linhas."}
        for indice in range(quantidade)
    ]
    with pytest.raises(ValidationError):
        Carrossel(**_carrossel(slides=slides))


@pytest.mark.parametrize("quantidade", [5, 6, 7, 8])
def test_carrossel_slides_validos_aceitos(quantidade):
    slides = [
        {"titulo": f"Slide {indice}", "corpo": "Uma linha.\nDuas linhas."}
        for indice in range(quantidade - 1)
    ]
    slides.append({"titulo": "Pare de perder venda", "corpo": "Comenta ORBITA.\n{link} na bio."})
    assert len(Carrossel(**_carrossel(slides=slides)).slides) == quantidade


def test_carrossel_titulo_acima_de_40_caracteres_rejeitado():
    with pytest.raises(ValidationError):
        Carrossel(**_carrossel(slides=[{"titulo": "T" * 41, "corpo": "Uma linha."}] * 1 + _carrossel()["slides"][1:]))


def test_carrossel_titulo_com_40_caracteres_aceito():
    slides = [{"titulo": "T" * 40, "corpo": "Uma linha."}] + _carrossel()["slides"][1:]
    assert len(Carrossel(**_carrossel(slides=slides)).slides) == 5


def test_carrossel_corpo_acima_de_3_linhas_rejeitado():
    with pytest.raises(ValidationError):
        Carrossel(**_carrossel(slides=[{"titulo": "Curto", "corpo": "1\n2\n3\n4"}] + _carrossel()["slides"][1:]))


def test_carrossel_corpo_com_3_linhas_aceito():
    slides = [{"titulo": "Curto", "corpo": "1\n2\n3"}] + _carrossel()["slides"][1:]
    assert len(Carrossel(**_carrossel(slides=slides)).slides) == 5


def test_carrossel_ultimo_slide_precede_a_cta():
    with pytest.raises(ValidationError) as exc:
        Carrossel(**_carrossel(slides=[
            {"titulo": "Slide 1", "corpo": "Uma linha."},
            {"titulo": "Slide 2", "corpo": "Uma linha."},
            {"titulo": "Slide 3", "corpo": "Uma linha."},
            {"titulo": "Slide 4", "corpo": "Uma linha."},
            {"titulo": "Slide 5", "corpo": "Só texto sem CTA."},
        ]))
    assert "cta" in str(exc.value).lower()


def test_carrossel_ultimo_slide_com_cta_aceito():
    carrossel = Carrossel(**_carrossel())
    assert carrossel.slides[-1].titulo == "Pare de perder venda"


def test_carrossel_hashtags_fora_de_3_a_5_rejeitadas():
    with pytest.raises(ValidationError):
        Carrossel(**_carrossel(hashtags=["#a", "#b"]))


# ===== Legenda =====


def test_legenda_valida():
    legenda = Legenda(**_legenda())
    assert legenda.headline == "Seu pixel não vê a venda."
    assert len(legenda.hashtags) == 4


def test_legenda_headline_vazia_rejeitada():
    with pytest.raises(ValidationError):
        Legenda(**_legenda(headline=""))


def test_legenda_corpo_vazio_rejeitado():
    with pytest.raises(ValidationError):
        Legenda(**_legenda(corpo=""))


def test_legenda_paragrafo_com_3_frases_rejeitado():
    with pytest.raises(ValidationError) as exc:
        Legenda(**_legenda(corpo="Primeira frase. Segunda frase. Terceira frase."))
    assert "frase" in str(exc.value).lower()


def test_legenda_paragrafo_com_2_frases_aceito():
    legenda = Legenda(**_legenda(corpo="Primeira frase. Segunda frase."))
    assert legenda.corpo.startswith("Primeira")


def test_legenda_hashtags_fora_de_3_a_5_rejeitadas():
    with pytest.raises(ValidationError):
        Legenda(**_legenda(hashtags=[f"#t{i}" for i in range(6)]))


def test_legenda_hashtags_validas_aceitas():
    assert len(Legenda(**_legenda(hashtags=list(HASHTAGS_5))).hashtags) == 5


# ===== Modelo comum =====


def test_divulgacao_detecta_publico():
    assert Divulgacao.detectado("Comenta ORBITA #publi") is True
    assert Divulgacao.detectado("Link de afiliado na bio") is True
    assert Divulgacao.detectado("Comenta ORBITA que te mando o passo a passo.") is False


def test_formatos_validos():
    assert VideoCurto(**_video()).formato == "video"
    assert Carrossel(**_carrossel()).formato == "carrossel"
    assert Legenda(**_legenda()).formato == "legenda"


def test_formato_invalido_rejeitado():
    with pytest.raises(ValidationError):
        VideoCurto(**_video(formato="podcast"))


def test_campos_desconhecidos_sao_ignorados():
    video = VideoCurto(**_video(campo_inesperado="ignorado"))
    assert not hasattr(video, "campo_inesperado")
