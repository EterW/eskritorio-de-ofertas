"""Testes da ENTRADA DE OFERTAS, do MATERIAL ORIGINAL e da integração NSI.

Contrato:

* ``config/fontes_ofertas.yaml`` carrega as fontes e diz **como** cada uma
  é acessada; fonte que exige login vira colagem manual de URL pelo dono;
* ``escritorio/dados/ofertas_inbox.txt`` é uma URL por linha; linha vazia e
  comentário são ignorados; URL inválida é dado, não exceção;
* o material original só é gerado quando o botão de gerar é confirmado, e
  ``perguntar_antes_de_gerar`` (padrão) faz o agente perguntar;
* a integração com o pipeline de ofertas não inventa preço nem comissão.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any


from escritorio.ia.nsi_schema import FichaOferta, Medidor
from escritorio.orquestrador.nsi_entradas import (
    ACESSO_MANUAL,
    CAMINHO_FONTES_PADRAO,
    EntradaOfertas,
    FonteOferta,
    FontesOferta,
    candidatas_do_inbox,
    carregar_fontes_ofertas,
    ler_inbox_ofertas,
    relatorio_fontes,
    urls_do_texto,
)
from escritorio.orquestrador.nsi_integracao import ficha_para_candidato
from escritorio.orquestrador.nsi_material import (
    FORMATO_VIDEO,
    GeradorMaterial,
    MaterialOriginal,
)

MEDIDOR = Medidor()

YAML_DE_TESTE = """
fonte_um:
  id: fonte_um
  nome: "Fonte Um"
  url: "https://fonte-um.test/"
  metodo: "colagem manual de URL pelo dono"
  ativa: true
  exige_login: true
  bloqueia_automacao: false
  observacao: "exige conta"

fonte_dois:
  id: fonte_dois
  nome: "Fonte Dois"
  url: "https://fonte-dois.test/"
  metodo: "leitura direta da pagina de produto pelo fetcher local"
  ativa: true
  exige_login: false
  bloqueia_automacao: false
  observacao: ""

fonte_tres:
  id: fonte_tres
  nome: "Fonte Tres"
  url: "https://fonte-tres.test/"
  ativa: false
"""


# ===================================================================== fontes

class TestFontesOfertas:
    def test_arquivo_real_existe_e_carrega(self) -> None:
        assert CAMINHO_FONTES_PADRAO.exists(), "config/fontes_ofertas.yaml tem que existir"
        fontes = carregar_fontes_ofertas()
        assert fontes.fontes
        assert not fontes.erros

    def test_arquivo_real_tem_as_fontes_da_especificacao(self) -> None:
        fontes = carregar_fontes_ofertas()
        ids = {fonte.id for fonte in fontes.fontes}
        assert "meta_ads_library" in ids
        assert "google_ads_transparency" in ids
        assert "tiktok_creative_center" in ids
        assert "marketplaces_infoproduto" in ids

    def test_fonte_que_exige_login_diz_acesso_manual(self) -> None:
        fontes = carregar_fontes_ofertas()
        meta = fontes.por_id("meta_ads_library")
        assert meta is not None
        assert meta.exige_login is True
        assert meta.acessivel_por_automacao is False
        assert ACESSO_MANUAL in meta.descricao_acesso()

    def test_fonte_legivel_por_automacao(self) -> None:
        fontes = carregar_fontes_ofertas()
        marketplace = fontes.por_id("marketplaces_infoproduto")
        assert marketplace is not None
        assert marketplace.acessivel_por_automacao is True
        assert "fetcher local" in marketplace.descricao_acesso()

    def test_arquivo_ausente_da_erro_explicito(self) -> None:
        fontes = carregar_fontes_ofertas(Path("config/nao-existe-fontes.yaml"))
        assert fontes.fontes == []
        assert fontes.erros
        assert "não encontrado" in fontes.erros[0]

    def test_arquivo_invalido_da_erro_explicito(self, tmp_path: Path) -> None:
        alvo = tmp_path / "fontes.yaml"
        alvo.write_text("chave:\n  - item\n  - outro\n", encoding="utf-8")
        fontes = carregar_fontes_ofertas(alvo)
        assert fontes.erros

    def test_fonte_sem_url_e_erro(self, tmp_path: Path) -> None:
        alvo = tmp_path / "fontes.yaml"
        alvo.write_text("fonte:\n  id: fonte\n  nome: Fonte\n", encoding="utf-8")
        fontes = carregar_fontes_ofertas(alvo)
        assert fontes.erros
        assert "sem URL" in fontes.erros[0]

    def test_le_o_yaml_de_teste(self, tmp_path: Path) -> None:
        alvo = tmp_path / "fontes.yaml"
        alvo.write_text(YAML_DE_TESTE, encoding="utf-8")
        fontes = carregar_fontes_ofertas(alvo)
        assert not fontes.erros
        assert len(fontes.fontes) == 3
        assert len(fontes.ativas) == 2
        assert [f.id for f in fontes.manuais] == ["fonte_um"]

    def test_linhas_de_acesso_mencionam_cada_fonte(self, tmp_path: Path) -> None:
        alvo = tmp_path / "fontes.yaml"
        alvo.write_text(YAML_DE_TESTE, encoding="utf-8")
        fontes = carregar_fontes_ofertas(alvo)
        texto = " ".join(fontes.linhas_de_acesso())
        assert "Fonte Um" in texto
        assert "Fonte Dois" in texto
        assert "Fonte Tres" in texto


# ===================================================================== inbox

class TestInbox:
    def test_le_uma_url_por_linha(self, tmp_path: Path) -> None:
        alvo = tmp_path / "inbox.txt"
        alvo.write_text(
            "# comentário\n"
            "\n"
            "https://a-fake.test/oferta\n"
            "https://b-fake.test/oferta\n",
            encoding="utf-8",
        )
        resultado = ler_inbox_ofertas(alvo)
        assert resultado.existe is True
        assert resultado.urls == ["https://a-fake.test/oferta", "https://b-fake.test/oferta"]
        assert resultado.invalidas == []

    def test_url_invalida_vira_dado(self, tmp_path: Path) -> None:
        alvo = tmp_path / "inbox.txt"
        alvo.write_text("javascript:alert(1)\nfile:///etc/passwd\n", encoding="utf-8")
        resultado = ler_inbox_ofertas(alvo)
        assert resultado.urls == []
        assert len(resultado.invalidas) == 2
        assert not resultado.erros

    def test_arquivo_ausente_da_erro(self, tmp_path: Path) -> None:
        resultado = ler_inbox_ofertas(tmp_path / "nao-existe.txt")
        assert resultado.existe is False
        assert resultado.erros

    def test_url_sem_esquema_e_normalizada(self, tmp_path: Path) -> None:
        alvo = tmp_path / "inbox.txt"
        alvo.write_text("exemplo-fake.test/oferta\n", encoding="utf-8")
        resultado = ler_inbox_ofertas(alvo)
        assert resultado.urls == ["https://exemplo-fake.test/oferta"]

    def test_url_duplicada_nao_repete(self, tmp_path: Path) -> None:
        alvo = tmp_path / "inbox.txt"
        alvo.write_text(
            "https://a-fake.test/oferta\nhttps://a-fake.test/oferta\n",
            encoding="utf-8",
        )
        resultado = ler_inbox_ofertas(alvo)
        assert len(resultado.urls) == 1

    def test_candidatas_do_inbox(self, tmp_path: Path) -> None:
        alvo = tmp_path / "inbox.txt"
        alvo.write_text("https://a-fake.test/oferta\n", encoding="utf-8")
        inbox = ler_inbox_ofertas(alvo)
        candidatas = candidatas_do_inbox(inbox)
        assert candidatas[0]["source_url"] == "https://a-fake.test/oferta"
        assert candidatas[0]["origem"] == "inbox"

    def test_urls_do_texto(self) -> None:
        achadas = urls_do_texto("olha isso https://a-fake.test/x e também https://b-fake.test/y")
        assert achadas == ["https://a-fake.test/x", "https://b-fake.test/y"]

    def test_relatorio_fontes_menciona_a_inbox(self, tmp_path: Path) -> None:
        inbox = ler_inbox_ofertas(tmp_path / "nao-existe.txt")
        fontes = FontesOferta(fontes=[FonteOferta(
            id="f", nome="Fonte", url="https://f.test/"
        )])
        linhas = relatorio_fontes(fontes, inbox)
        texto = " ".join(linhas)
        assert "Caixa de entrada" in texto
        assert "indisponível" in texto


class TestEntradaOfertas:
    def test_fachada_carrega_fontes_e_inbox(self, tmp_path: Path) -> None:
        inbox = tmp_path / "inbox.txt"
        inbox.write_text("https://a-fake.test/oferta\n", encoding="utf-8")
        entrada = EntradaOfertas(
            caminho_fontes=CAMINHO_FONTES_PADRAO,
            caminho_inbox=inbox,
        ).carregar()
        assert entrada.carregado is True
        assert entrada.fontes.fontes
        assert entrada.inbox.urls == ["https://a-fake.test/oferta"]
        assert not entrada.fontes.erros

    def test_fachada_serializa(self, tmp_path: Path) -> None:
        entrada = EntradaOfertas(
            caminho_fontes=CAMINHO_FONTES_PADRAO,
            caminho_inbox=tmp_path / "inbox.txt",
        ).carregar()
        dados = entrada.to_dict()
        assert "fontes" in dados
        assert "inbox" in dados


# ===================================================================== material

class ClienteFalso:
    def __init__(self, payload: dict[str, Any] | None = None, *, erro: Exception | None = None) -> None:
        self.payload = payload or {}
        self.erro = erro
        self.chamadas: list[dict[str, Any]] = []

    async def chat_json_livre(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        json_schema: dict[str, Any],
        max_attempts: int = 2,
    ) -> dict[str, Any]:
        self.chamadas.append({"model": model, "messages": messages})
        if self.erro is not None:
            raise self.erro
        return dict(self.payload)


def _ficha() -> FichaOferta:
    return FichaOferta(
        url="https://oferta-fake.test/curso",
        nome=MEDIDOR.texto_medido("Curso de Tráfego Pago", fonte="og:title"),
        preco=MEDIDOR.medido(197.0, fonte="HTML"),
        garantia=MEDIDOR.texto_medido("Garantia de 7 dias", fonte="texto"),
        urgencia=MEDIDOR.texto_medido("Ultimas 10 vagas", fonte="texto"),
        prova_social=MEDIDOR.texto_medido("Mais de 5.000 alunos", fonte="texto"),
    )


class TestMaterialOriginal:
    def test_botao_confirmado_gera(self) -> None:
        decisao = GeradorMaterial().decidir(confirmado=True)
        assert decisao.gerar is True

    def test_botao_negado_nao_gera(self) -> None:
        decisao = GeradorMaterial().decidir(confirmado=False)
        assert decisao.gerar is False
        assert "não quer" in decisao.motivo

    def test_sem_confirmacao_e_com_perguntar_ligado_pergunta(self) -> None:
        decisao = GeradorMaterial().decidir(confirmado=None, perguntar_antes_de_gerar=True)
        assert decisao.gerar is False
        assert decisao.perguntou is True
        assert "confirmar" in decisao.motivo

    def test_sem_confirmacao_e_com_perguntar_desligado_nao_gera(self) -> None:
        decisao = GeradorMaterial().decidir(confirmado=None, perguntar_antes_de_gerar=False)
        assert decisao.gerar is False
        assert decisao.perguntou is False

    def test_prompt_nao_carrega_material_de_terceiro(self) -> None:
        cliente = ClienteFalso({
            "gancho": "Gancho original",
            "roteiro": ["Bloco 1"],
            "cta": "Comenta EU QUERO",
            "legenda": "Legenda original",
            "hashtags": ["#tráfego"],
        })
        gerador = GeradorMaterial(cliente)
        material = asyncio.run(gerador.gerar(
            _ficha(), angulo="ângulo", estrutura=["dor", "promessa"], palavra_cta="EU QUERO"
        ))
        assert material.ok
        assert material.gancho == "Gancho original"
        assert material.llm_aplicado is True
        prompt = cliente.chamadas[0]["messages"][0]["content"]
        assert "ORIGINAL" in prompt
        assert "nunca copie" in prompt.lower()

    def test_linter_barra_promessa_de_ganho(self) -> None:
        cliente = ClienteFalso({
            "gancho": "Lucro garantido em 30 dias",
            "roteiro": ["Bloco"],
            "cta": "Comenta EU QUERO",
            "legenda": "Legenda",
            "hashtags": [],
        })
        material = asyncio.run(GeradorMaterial(cliente).gerar(
            _ficha(), angulo="a", estrutura=[], palavra_cta="EU QUERO"
        ))
        assert any("Promessa proibida" in aviso for aviso in material.avisos)

    def test_linter_avisa_ausencia_da_palavra_cta(self) -> None:
        cliente = ClienteFalso({
            "gancho": "Gancho",
            "roteiro": ["Bloco"],
            "cta": "Comenta AGORA",
            "legenda": "Legenda",
            "hashtags": [],
        })
        material = asyncio.run(GeradorMaterial(cliente).gerar(
            _ficha(), angulo="a", estrutura=[], palavra_cta="EU QUERO"
        ))
        assert any("palavra-chave" in aviso for aviso in material.avisos)

    def test_llm_quebrado_nao_quebra_o_bloco(self) -> None:
        cliente = ClienteFalso(erro=RuntimeError("ollama fora"))
        material = asyncio.run(GeradorMaterial(cliente).gerar(_ficha()))
        assert material.ok is False
        assert material.avisos
        assert "não gerado" in material.avisos[0]

    def test_material_serializa(self) -> None:
        material = MaterialOriginal(formato=FORMATO_VIDEO, gancho="g", roteiro=["r"])
        dados = material.to_dict()
        assert dados["formato"] == FORMATO_VIDEO
        assert dados["roteiro"] == ["r"]


# ===================================================================== integração

class TestIntegracaoPipelineDeOfertas:
    def test_ficha_vira_candidato(self) -> None:
        resultado = ficha_para_candidato(_ficha(), nicho="marketing")
        assert resultado.ok
        assert resultado.candidato is not None
        assert resultado.candidato.price == 197.0
        assert resultado.candidato.niche == "marketing"
        assert resultado.candidato.ticket_band == "mid_ticket"
        assert resultado.candidato.source_url == "https://oferta-fake.test/curso"

    def test_sem_preco_da_erro_e_nao_inventa(self) -> None:
        ficha = _ficha()
        ficha.preco = MEDIDOR.indisponivel(fonte="página")
        resultado = ficha_para_candidato(ficha)
        assert resultado.ok is False
        assert resultado.candidato is None
        assert any("Preço indisponível" in erro for erro in resultado.erros)

    def test_sem_nome_da_erro_e_nao_inventa(self) -> None:
        ficha = _ficha()
        ficha.nome = MEDIDOR.texto_indisponivel(fonte="página")
        resultado = ficha_para_candidato(ficha)
        assert resultado.ok is False
        assert any("Nome da oferta indisponível" in erro for erro in resultado.erros)

    def test_comissao_ausente_fica_registrada(self) -> None:
        resultado = ficha_para_candidato(_ficha())
        assert resultado.candidato is not None
        assert resultado.candidato.commission == 0.0
        assert any("comissão" in item for item in resultado.campos_indisponiveis)

    def test_comissao_do_dono_entra(self) -> None:
        resultado = ficha_para_candidato(_ficha(), comissao=49.25)
        assert resultado.candidato is not None
        assert resultado.candidato.commission == 49.25
        assert resultado.candidato.commission_rate > 0

    def test_sinais_sao_traduzidos(self) -> None:
        ficha = _ficha()
        ficha.urgencia = MEDIDOR.texto_medido("Ultimas 10 vagas", fonte="texto")
        ficha.prova_social = MEDIDOR.texto_medido("Mais de 5.000 alunos", fonte="texto")
        ficha.pixels = ["Meta Pixel"]
        resultado = ficha_para_candidato(ficha)
        assert resultado.candidato is not None
        assert "urgencia" in resultado.candidato.signals
        assert "prova_social" in resultado.candidato.signals
        assert "pixel" in resultado.candidato.signals
