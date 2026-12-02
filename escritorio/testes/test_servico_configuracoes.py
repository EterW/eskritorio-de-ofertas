"""Serviço de configurações: edição de YAML linha a linha preservando comentários."""

from __future__ import annotations

from pathlib import Path

import pytest

from escritorio.orquestrador.nsi_estimador import parse_estimativas_yaml
from escritorio.servicos import configuracoes as cfg

YAML = """# Cabeçalho que não pode sumir
#
margem:
  taxas: 0.08          # taxa da plataforma
  reembolso: 0.05
  lucro_desejado: 0.3  # 30%

ctr: 0.01              # 1% de cliques
nome: "apex"
material:
  perguntar_antes_de_gerar: true
"""


def test_editar_valor_aninhado_preserva_comentarios() -> None:
    novo = cfg.editar_yaml(YAML, ("margem", "taxas"), 0.1)
    assert "  taxas: 0.1          # taxa da plataforma\n" in novo
    assert novo.startswith("# Cabeçalho que não pode sumir\n#\n")
    assert parse_estimativas_yaml(novo)["margem"]["taxas"] == 0.1
    # o resto fica idêntico, linha a linha
    antigas, novas = YAML.splitlines(), novo.splitlines()
    assert len(antigas) == len(novas)
    assert [a for a, b in zip(antigas, novas, strict=True) if a != b] == ["  taxas: 0.08          # taxa da plataforma"]


def test_editar_valor_de_topo_bool_e_texto() -> None:
    novo = cfg.editar_yaml(YAML, ("ctr",), 0.02)
    novo = cfg.editar_yaml(novo, ("material", "perguntar_antes_de_gerar"), False)
    novo = cfg.editar_yaml(novo, ("nome",), "outro nome")
    dados = parse_estimativas_yaml(novo)
    assert dados["ctr"] == 0.02
    assert dados["material"]["perguntar_antes_de_gerar"] is False
    assert dados["nome"] == "outro nome"
    assert "ctr: 0.02              # 1% de cliques" in novo


def test_mesma_subchave_em_secoes_diferentes_nao_confunde() -> None:
    texto = "a:\n  x: 1\nb:\n  x: 2\n"
    novo = cfg.editar_yaml(texto, ("b", "x"), 5)
    assert parse_estimativas_yaml(novo) == {"a": {"x": 1}, "b": {"x": 5}}


def test_chave_inexistente_e_erro_explicito() -> None:
    with pytest.raises(cfg.ChaveNaoEncontrada):
        cfg.editar_yaml(YAML, ("margem", "nao_existe"), 1)
    with pytest.raises(cfg.ChaveNaoEncontrada):
        cfg.editar_yaml(YAML, ("sumiu",), 1)


def test_formatar_escalar() -> None:
    assert cfg.formatar_escalar(True) == "true"
    assert cfg.formatar_escalar(3) == "3"
    assert cfg.formatar_escalar(150.0) == "150.0"
    assert cfg.formatar_escalar("08:00") == '"08:00"'
    with pytest.raises(ValueError):
        cfg.formatar_escalar('tem "aspas"')


def test_crlf_preservado() -> None:
    texto = "a:\r\n  x: 1  # c\r\n"
    assert cfg.editar_yaml(texto, ("a", "x"), 2) == "a:\r\n  x: 2  # c\r\n"


# ------------------------------------------------------------------ validação

@pytest.mark.parametrize(("tipo", "texto", "ok"), [
    ("fracao", "0.08", True),
    ("fracao", "0,08", True),
    ("fracao", "1.5", False),
    ("fracao", "abc", False),
    ("fracao", "", False),
    ("inteiro", "3", True),
    ("inteiro", "3.5", False),
    ("horario", "08:30", True),
    ("horario", "25:00", False),
    ("horario", "8h", False),
])
def test_validar_por_tipo(tipo: str, texto: str, ok: bool) -> None:
    campo = cfg.CampoConfig("x", "X", "g", "a.yaml", ("x",), tipo, padrao=0, minimo=0, maximo=1 if tipo == "fracao" else 10)
    valor, erro = campo.converter(texto)
    assert (erro is None) is ok, erro


# ------------------------------------------------------------------ serviço

def _pasta(tmp_path: Path) -> Path:
    pasta = tmp_path / "config"
    raiz = Path(__file__).resolve().parents[2] / "config"
    pasta.mkdir()
    for nome in ("estimativas.yaml", "fontes_ofertas.yaml"):
        (pasta / nome).write_text((raiz / nome).read_text(encoding="utf-8"), encoding="utf-8")
    return pasta


def test_servico_cria_arquivos_que_faltam_e_le_padroes(tmp_path: Path) -> None:
    servico = cfg.ServicoConfiguracoes(_pasta(tmp_path))
    assert (tmp_path / "config" / "interface.yaml").exists()
    assert (tmp_path / "config" / "radar_reclamacoes.yaml").exists()
    assert servico.modo_natal() == "ligado"
    assert len(servico.agentes_com_gorro()) == 6
    assert servico.perguntar_antes_de_gerar() is True
    assert servico.radar_horario() == "08:00"


def test_definir_valida_e_salvar_grava_preservando_comentarios(tmp_path: Path) -> None:
    pasta = _pasta(tmp_path)
    servico = cfg.ServicoConfiguracoes(pasta)
    assert servico.definir("margem.taxas", "2") is not None  # fora da faixa: não muda
    assert servico.definir("margem.taxas", "0,1") is None
    assert servico.definir("material.perguntar_antes_de_gerar", False) is None
    assert servico.pendente()
    servico.salvar()
    assert not servico.pendente()
    texto = (pasta / "estimativas.yaml").read_text(encoding="utf-8")
    assert "  taxas: 0.1          # taxa de plataforma + pagamento (estimado)" in texto
    assert "# ATENÇÃO: todos os números aqui são PREMISSAS INICIAIS" in texto
    assert cfg.ServicoConfiguracoes(pasta).perguntar_antes_de_gerar() is False


def test_fontes_de_ofertas_sao_campos(tmp_path: Path) -> None:
    pasta = _pasta(tmp_path)
    servico = cfg.ServicoConfiguracoes(pasta)
    ids = [c.ident for c in servico.campos() if c.grupo == cfg.GRUPO_FONTES]
    assert "fonte.meta_ads_library" in ids
    servico.definir("fonte.meta_ads_library", False)
    servico.salvar()
    dados = parse_estimativas_yaml((pasta / "fontes_ofertas.yaml").read_text(encoding="utf-8"))
    assert dados["meta_ads_library"]["ativa"] is False


def test_restaurar_padrao(tmp_path: Path) -> None:
    pasta = _pasta(tmp_path)
    servico = cfg.ServicoConfiguracoes(pasta)
    servico.definir("ctr", "0.5")
    servico.definir("natal.modo", "desligado")
    servico.salvar()
    servico.restaurar_padrao()
    assert servico.valor("ctr") == 0.01
    assert cfg.ServicoConfiguracoes(pasta).modo_natal() == "ligado"


def test_agentes_com_gorro_valida_ids(tmp_path: Path) -> None:
    servico = cfg.ServicoConfiguracoes(_pasta(tmp_path), agentes_validos=("diretor", "funil", "numeros"))
    assert servico.definir("natal.agentes_com_gorro", "diretor, xyz") is not None
    assert servico.definir("natal.agentes_com_gorro", "diretor,funil") is None
    assert servico.agentes_com_gorro() == cfg.AGENTES_GORRO_PADRAO  # o app só vê o que foi salvo
    servico.salvar()
    assert servico.agentes_com_gorro() == ("diretor", "funil")


def test_alternar_natal_grava_na_hora(tmp_path: Path) -> None:
    pasta = _pasta(tmp_path)
    servico = cfg.ServicoConfiguracoes(pasta)
    assert servico.alternar_natal() == "desligado"
    assert cfg.ServicoConfiguracoes(pasta).modo_natal() == "desligado"
    assert servico.alternar_natal() == "ligado"


def test_arquivo_corrompido_cai_no_padrao_sem_quebrar(tmp_path: Path) -> None:
    pasta = _pasta(tmp_path)
    (pasta / "interface.yaml").write_text("natal:\n\tmodo: x\n", encoding="utf-8")
    servico = cfg.ServicoConfiguracoes(pasta)
    assert servico.modo_natal() == "ligado"
    assert servico.erros_leitura


@pytest.mark.parametrize(("modo", "dia", "ativo"), [
    ("ligado", (2026, 7, 1), True),
    ("desligado", (2026, 12, 25), False),
    ("auto", (2026, 12, 1), True),
    ("auto", (2027, 1, 6), True),
    ("auto", (2027, 1, 7), False),
    ("auto", (2026, 11, 30), False),
])
def test_natal_ativo(modo: str, dia: tuple[int, int, int], ativo: bool) -> None:
    from datetime import date
    assert cfg.natal_ativo(modo, date(*dia)) is ativo
