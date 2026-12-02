"""PASSO 1 — Base de conhecimento versionada (Fuzenix + Órbita/Eduzz).

Testes offline, sem rede e sem ler .env*. Cobrem:
- YAML da base é válido e carrega todos os fatos do PASSO 1.
- Status inválido é rejeitado na carga.
- Fato com status "confirmar" é sinalizado.
- Consulta: listar por status e verificar se um termo pertence à base.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from escritorio.ia.conhecimento import (
    STATUS_CONFIRMADO,
    STATUS_CONFIRMAR,
    STATUS_INFORMADO,
    BaseConhecimento,
    ErroBaseConhecimento,
    carregar_base,
    parse_yaml,
)

RAIZ_PROJETO = Path(__file__).resolve().parents[2]
ARQUIVO_BASE = RAIZ_PROJETO / "config" / "conhecimento" / "fuzenix_orbita.yaml"

STATUS_VALIDOS = (STATUS_CONFIRMADO, STATUS_INFORMADO, STATUS_CONFIRMAR)


# ===== Parser YAML mínimo =====


def test_parse_yaml_lê_lista_de_mapas():
    texto = textwrap.dedent(
        """
        chave:
          - fato: "primeiro"
            status: confirmado
          - fato: "segundo"
            status: informado
        """
    )
    dados = parse_yaml(texto)
    assert dados == {
        "chave": [
            {"fato": "primeiro", "status": "confirmado"},
            {"fato": "segundo", "status": "informado"},
        ]
    }


def test_parse_yaml_aceita_comentarios_e_aspas_simples():
    texto = textwrap.dedent(
        """
        # comentário de topo
        integracao:
          - fato: 'Integração Fuzenix ↔ Eduzz (Órbita)'  # comentário na linha
            status: confirmar
        """
    )
    dados = parse_yaml(texto)
    assert dados["integracao"][0]["status"] == STATUS_CONFIRMAR
    assert "↔" in dados["integracao"][0]["fato"]


def test_parse_yaml_rejeita_estrutura_indefinida():
    with pytest.raises(ErroBaseConhecimento):
        parse_yaml("chave: [lista, nao, suportada]")


def test_parse_yaml_rejeita_tabs():
    with pytest.raises(ErroBaseConhecimento):
        parse_yaml("chave:\n\t- fato: x\n")


# ===== Base real do projeto =====


def test_base_real_existe_e_e_yaml_valido():
    assert ARQUIVO_BASE.exists(), f"base ausente: {ARQUIVO_BASE}"
    dados = parse_yaml(ARQUIVO_BASE.read_text(encoding="utf-8"))
    assert set(dados) == {"orbita_eduzz", "fuzenix", "integracao"}


def test_base_real_carrega_e_valida():
    base = carregar_base(ARQUIVO_BASE)
    assert isinstance(base, BaseConhecimento)
    assert base.total_fatos == 10
    assert base.total_por_status(STATUS_CONFIRMADO) == 3
    assert base.total_por_status(STATUS_INFORMADO) == 6
    assert base.total_por_status(STATUS_CONFIRMAR) == 1


def test_base_real_tem_fatos_confirmados_da_eduzz():
    base = carregar_base(ARQUIVO_BASE)
    confirmados = base.listar_por_status(STATUS_CONFIRMADO)
    textos = " ".join(f.fato for f in confirmados)
    assert "Eduzz é plataforma de vendas e pagamentos" in textos
    assert "Órbita é o painel da Eduzz" in textos


def test_base_real_integracao_esta_para_confirmar():
    base = carregar_base(ARQUIVO_BASE)
    para_confirmar = base.listar_por_status(STATUS_CONFIRMAR)
    assert len(para_confirmar) == 1
    assert "Integração Fuzenix ↔ Eduzz (Órbita)" in para_confirmar[0].fato
    assert para_confirmar[0].categoria == "integracao"


def test_fato_confirmar_e_sinalizado():
    base = carregar_base(ARQUIVO_BASE)
    sinalizados = base.fatos_para_confirmar()
    assert len(sinalizados) == 1
    assert "Integração Fuzenix ↔ Eduzz (Órbita)" in sinalizados[0].fato


# ===== Validação de status =====


def _base_valida_em_arquivo(tmp_path: Path, conteudo: str) -> Path:
    arquivo = tmp_path / "base.yaml"
    arquivo.write_text(textwrap.dedent(conteudo), encoding="utf-8")
    return arquivo


def test_status_invalido_e_rejeitado(tmp_path: Path):
    arquivo = _base_valida_em_arquivo(
        tmp_path,
        """
        fuzenix:
          - fato: "Player de vídeo próprio com VSL interativa"
            status: confirmado
          - fato: "Fato com status inválido"
            status: talvez
        """,
    )
    with pytest.raises(ErroBaseConhecimento) as exc:
        carregar_base(arquivo)
    assert "talvez" in str(exc.value)


def test_status_vazio_e_rejeitado(tmp_path: Path):
    arquivo = _base_valida_em_arquivo(
        tmp_path,
        """
        fuzenix:
          - fato: "Fato sem status"
            status: ""
        """,
    )
    with pytest.raises(ErroBaseConhecimento):
        carregar_base(arquivo)


def test_fato_sem_texto_e_rejeitado(tmp_path: Path):
    arquivo = _base_valida_em_arquivo(
        tmp_path,
        """
        fuzenix:
          - fato: ""
            status: confirmado
        """,
    )
    with pytest.raises(ErroBaseConhecimento):
        carregar_base(arquivo)


def test_categoria_com_lista_vazia_e_aceita(tmp_path: Path):
    arquivo = _base_valida_em_arquivo(tmp_path, "vazia: []\n")
    base = carregar_base(arquivo)
    assert base.total_fatos == 0


# ===== Consultas =====


def test_listar_por_status_separa_os_grupos():
    base = carregar_base(ARQUIVO_BASE)
    confirmados = base.listar_por_status(STATUS_CONFIRMADO)
    informados = base.listar_por_status(STATUS_INFORMADO)
    assert all(f.status == STATUS_CONFIRMADO for f in confirmados)
    assert all(f.status == STATUS_INFORMADO for f in informados)
    assert len(confirmados) == 3
    assert len(informados) == 6


def test_listar_por_status_desconhecido_retorna_vazio():
    base = carregar_base(ARQUIVO_BASE)
    assert base.listar_por_status("talvez") == []


def test_termo_na_base_e_reconhecido():
    base = carregar_base(ARQUIVO_BASE)
    assert base.termo_na_base("VSL interativa") is True
    assert base.termo_na_base("Órbita") is True
    assert base.termo_na_base("Pixel e API de Conversões") is True


def test_termo_fora_da_base_nao_e_reconhecido():
    base = carregar_base(ARQUIVO_BASE)
    assert base.termo_na_base("event_id") is False
    assert base.termo_na_base("recuperação 24/7") is False
    assert base.termo_na_base("checkout transparente") is False


def test_termo_ignora_acentos_e_maiusculas():
    base = carregar_base(ARQUIVO_BASE)
    assert base.termo_na_base("orbita") is True
    assert base.termo_na_base("ORBITA") is True
    assert base.termo_na_base("eduzz") is True


def test_termo_busca_encontra_fato_que_o_contem():
    base = carregar_base(ARQUIVO_BASE)
    assert base.termo_na_base("coprodutores") is True
    assert base.termo_na_base("ofertas escaladas") is True


def test_termo_vazio_nao_e_reconhecido():
    base = carregar_base(ARQUIVO_BASE)
    assert base.termo_na_base("") is False
    assert base.termo_na_base("   ") is False


def test_buscar_fatos_devolve_ocorrencias_com_status():
    base = carregar_base(ARQUIVO_BASE)
    achados = base.buscar_fatos("Integração")
    assert len(achados) == 1
    assert achados[0].status == STATUS_CONFIRMAR
