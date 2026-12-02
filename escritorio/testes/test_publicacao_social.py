"""PASSO 5 — Publicação pelo próprio agente.

Nenhum teste toca a rede: o conector usado é sempre o FALSO. O arquivo de
configuração, o log de publicação e o kill switch vão para tmp_path.

A lista de casos vem do PASSO 6 da especificação (docs/agente_social_media.md,
linhas 119-129).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from escritorio.agentes_reais.social_media import (
    FORMATO_LEGENDA,
    FORMATO_VIDEO,
    SocialMediaService,
    TEMA_PADRAO,
)
from escritorio.publicacao.conectores import (
    REDE_INSTAGRAM,
    ConectorFalso,
    ConectorInstagram,
    ResultadoPublicacao,
)
from escritorio.publicacao.config import (
    MODO_AGENDADO,
    MODO_AUTOMATICO,
    MODO_MANUAL,
    ConfigPublicacao,
    ErroConfigPublicacao,
    carregar_config_publicacao,
)
from escritorio.publicacao.log import LogPublicacao
from escritorio.publicacao.servico import (
    ESTADO_BLOQUEADO,
    ESTADO_ENVIADO,
    ESTADO_FALHOU,
    ESTADO_PENDENTE,
    ServicoPublicacao,
    StatusPublicacao,
)
from escritorio.ia.schemas_social import STATUS_APROVADO as ESTADO_APROVADO

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


# ===== Fakes =====


class ClienteOllamaFalso:
    """Cliente Ollama falso: devolve respostas JSON pré-programadas."""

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


def _legenda_payload(**kwargs) -> dict[str, Any]:
    dados = {
        "tema": TEMA_PADRAO,
        "formato": FORMATO_LEGENDA,
        "headline": "Seu pixel não vê a venda.",
        "corpo": "A VSL roda na Fuzenix. A Órbita (Eduzz) cuida da venda.",
        "hashtags": ["#vsl", "#pixel", "#eduzz"],
    }
    dados.update(kwargs)
    return dados


def _servico_social(repository, tmp_path: Path, respostas: list[dict[str, Any]]) -> SocialMediaService:
    return SocialMediaService(
        repository=repository,
        client=ClienteOllamaFalso(respostas),
        reports_dir=tmp_path / "relatorios" / "social_media",
        model="qwen3:8b",
    )


# ===== Configuração =====


def test_config_padrao_e_manual_e_dry_run(tmp_path: Path):
    config = carregar_config_publicacao(tmp_path / "publicacao.yaml")
    assert config.modo_padrao == MODO_MANUAL
    assert config.dry_run is True
    assert config.conector_padrao == REDE_INSTAGRAM


def test_config_carrega_contas(tmp_path: Path):
    caminho = tmp_path / "publicacao.yaml"
    caminho.write_text(
        "\n".join(
            [
                "modo_padrao: automatico",
                "dry_run: false",
                "conector: instagram",
                "contas:",
                "  - nome: conta_principal",
                "    rede: instagram",
                "    modo: automatico",
                "    auto_confirmado: true",
                "    max_por_dia: 5",
                "    intervalo_min_min: 60",
                "    janela: 09:00-21:00",
            ]
        ),
        encoding="utf-8",
    )
    config = carregar_config_publicacao(caminho)
    assert config.modo_padrao == MODO_AUTOMATICO
    assert config.dry_run is False
    assert len(config.contas) == 1
    conta = config.contas[0]
    assert conta.nome == "conta_principal"
    assert conta.rede == REDE_INSTAGRAM
    assert conta.modo == MODO_AUTOMATICO
    assert conta.auto_confirmado is True
    assert conta.max_por_dia == 5
    assert conta.intervalo_min_min == 60
    assert conta.janela == "09:00-21:00"


def test_config_ausente_usa_padroes(tmp_path: Path):
    config = carregar_config_publicacao(tmp_path / "nao_existe.yaml")
    assert config.modo_padrao == MODO_MANUAL
    assert config.dry_run is True
    assert config.contas == []


def test_config_invalido_levanta_erro(tmp_path: Path):
    caminho = tmp_path / "publicacao.yaml"
    caminho.write_text("modo_padrao: automagico\n", encoding="utf-8")
    with pytest.raises(ErroConfigPublicacao):
        carregar_config_publicacao(caminho)


def test_config_gerado_por_padrao_e_legivel():
    texto = ConfigPublicacao.padrao().to_yaml()
    assert "modo_padrao: manual" in texto
    assert "dry_run: true" in texto
    assert "conector: instagram" in texto


# ===== Conector falso =====


def test_conector_falso_publica_e_devolve_id():
    conector = ConectorFalso(rede=REDE_INSTAGRAM)
    resultado = conector.publicar(_item_publicavel(), midia_path=None)
    assert isinstance(resultado, ResultadoPublicacao)
    assert resultado.ok is True
    assert resultado.id_publicacao
    assert conector.chamadas == 1


def test_conector_falso_pode_falhar():
    conector = ConectorFalso(rede=REDE_INSTAGRAM, falhar=True, mensagem="erro simulado")
    resultado = conector.publicar(_item_publicavel(), midia_path=None)
    assert resultado.ok is False
    assert "erro simulado" in resultado.erro


def test_conector_falso_valida_conta():
    conector = ConectorFalso(rede=REDE_INSTAGRAM, conta_valida=False)
    resultado = conector.validar_conta("conta")
    assert resultado.ok is False
    assert resultado.detalhe


def test_conector_instagram_e_esqueleto_sem_rede():
    """O conector real é só esqueleto: valida conta, mas nunca chama a rede."""
    conector = ConectorInstagram(token="tok-secreto-123", ig_id="1789")
    assert conector.configured is True
    resultado = conector.validar_conta("1789")
    assert resultado.ok is True
    # Publicar sem transporte não pode chegar na rede: falha local e explícita.
    resultado = conector.publicar(_item_publicavel(), midia_path=None)
    assert resultado.ok is False
    assert "skeleton" in resultado.erro.lower() or "esqueleto" in resultado.erro.lower()


def test_conector_instagram_nao_chama_http():
    """O esqueleto do Instagram não importa biblioteca de rede nenhuma."""
    import ast

    import escritorio.publicacao.conectores as conectores

    fonte = Path(conectores.__file__).read_text(encoding="utf-8")
    arvore = ast.parse(fonte)
    importados: set[str] = set()
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            importados.update(alias.name.split(".")[0] for alias in no.names)
        elif isinstance(no, ast.ImportFrom) and no.module:
            importados.add(no.module.split(".")[0])

    for biblioteca in ("httpx", "requests", "urllib", "socket", "aiohttp"):
        assert biblioteca not in importados, f"{biblioteca} importado no conector"


# ===== Serviço: travas obrigatórias =====


def _servico_publicacao(
    repository,
    tmp_path: Path,
    *,
    modo: str = MODO_MANUAL,
    dry_run: bool = True,
    auto_confirmado: bool = False,
    conector: ConectorFalso | None = None,
    max_por_dia: int = 10,
    intervalo_min_min: int = 0,
    janela: str = "00:00-23:59",
    relogio: Any = None,
) -> tuple[ServicoPublicacao, ConectorFalso, LogPublicacao]:
    conector = conector or ConectorFalso(rede=REDE_INSTAGRAM)
    config = ConfigPublicacao(
        modo_padrao=modo,
        dry_run=dry_run,
        conector_padrao=REDE_INSTAGRAM,
        contas=[
            config_conta(modo=modo, auto_confirmado=auto_confirmado, max_por_dia=max_por_dia,
                         intervalo_min_min=intervalo_min_min, janela=janela)
        ],
    )
    log = LogPublicacao(tmp_path / "publicacoes.jsonl")
    servico = ServicoPublicacao(
        repository=repository,
        config=config,
        conector=conector,
        log=log,
        relogio=relogio or (lambda: 1_700_000_000.0),
    )
    return servico, conector, log


def config_conta(
    *,
    nome: str = "conta_principal",
    rede: str = REDE_INSTAGRAM,
    modo: str = MODO_MANUAL,
    auto_confirmado: bool = False,
    max_por_dia: int = 10,
    intervalo_min_min: int = 0,
    janela: str = "00:00-23:59",
) -> Any:
    from escritorio.publicacao.config import ContaPublicacao

    return ContaPublicacao(
        nome=nome,
        rede=rede,
        modo=modo,
        auto_confirmado=auto_confirmado,
        max_por_dia=max_por_dia,
        intervalo_min_min=intervalo_min_min,
        janela=janela,
    )


def _item_publicavel(**kwargs) -> Any:
    """Item aprovado, sem avisos, pronto para publicar."""
    from escritorio.agentes_reais.social_media import ItemSocialMedia

    return ItemSocialMedia(
        id=kwargs.get("id", "sm-abc123"),
        formato=kwargs.get("formato", FORMATO_LEGENDA),
        tema=kwargs.get("tema", TEMA_PADRAO),
        status=kwargs.get("status", ESTADO_APROVADO),
        eh_afiliado=kwargs.get("eh_afiliado", False),
        palavra_cta=kwargs.get("palavra_cta", "ORBITA"),
        link=kwargs.get("link", "link da bio"),
        midia_path=kwargs.get("midia_path", None),
        avisos=[],
        conteudo=kwargs.get(
            "conteudo",
            {
                "tema": TEMA_PADRAO,
                "formato": FORMATO_LEGENDA,
                "headline": "Seu pixel não vê a venda.",
                "corpo": "A VSL roda na Fuzenix. A Órbita (Eduzz) cuida da venda.",
                "hashtags": ["#vsl", "#pixel", "#eduzz"],
            },
        ),
    )


def _item_com_bloqueio() -> Any:
    from escritorio.ia.linter_social import NIVEL_BLOQUEIA, Achado

    item = _item_publicavel()
    item.avisos = [
        Achado(
            nivel=NIVEL_BLOQUEIA,
            regra="absoluto",
            trecho="Zero recuperação automática.",
            mensagem="Absoluto proibido.",
        )
    ]
    return item


def _item_com_aviso() -> Any:
    from escritorio.ia.linter_social import NIVEL_AVISO, Achado

    item = _item_publicavel()
    item.avisos = [
        Achado(
            nivel=NIVEL_AVISO,
            regra="termo_fora_da_base",
            trecho="event_id dedupado",
            mensagem="Termo fora da base.",
        )
    ]
    return item


@pytest.mark.asyncio
async def test_item_com_bloqueio_nunca_publica_em_nenhum_modo(repository, tmp_path):
    for modo in (MODO_MANUAL, MODO_AGENDADO, MODO_AUTOMATICO):
        servico, conector, _ = _servico_publicacao(
            repository, tmp_path, modo=modo, auto_confirmado=True, dry_run=False
        )
        resultado = await servico.publicar_item(_item_com_bloqueio(), conta="conta_principal")
        assert resultado.estado == ESTADO_BLOQUEADO
        assert conector.chamadas == 0


@pytest.mark.asyncio
async def test_automatico_com_aviso_nao_publica(repository, tmp_path):
    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False
    )
    resultado = await servico.publicar_item(_item_com_aviso(), conta="conta_principal")
    assert resultado.estado != ESTADO_ENVIADO
    assert conector.chamadas == 0


@pytest.mark.asyncio
async def test_automatico_sem_aviso_publica(repository, tmp_path):
    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False
    )
    resultado = await servico.publicar_item(_item_publicavel(), conta="conta_principal")
    assert resultado.estado == ESTADO_ENVIADO
    assert conector.chamadas == 1


@pytest.mark.asyncio
async def test_automatico_sem_auto_confirmado_comporta_como_manual(repository, tmp_path):
    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=False, dry_run=False
    )
    resultado = await servico.publicar_item(_item_publicavel(), conta="conta_principal")
    # Modo manual: fica na fila esperando o dono, não sai.
    assert resultado.estado == ESTADO_PENDENTE
    assert conector.chamadas == 0


@pytest.mark.asyncio
async def test_manual_precisa_de_confirmacao_do_dono(repository, tmp_path):
    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_MANUAL, dry_run=False
    )
    item = _item_publicavel(status="rascunho")
    resultado = await servico.publicar_item(item, conta="conta_principal")
    assert resultado.estado == ESTADO_PENDENTE
    assert conector.chamadas == 0

    confirmado = await servico.confirmar(resultado.id)
    assert confirmado.estado == ESTADO_ENVIADO
    assert conector.chamadas == 1


@pytest.mark.asyncio
async def test_dry_run_nao_chama_o_conector_de_envio(repository, tmp_path):
    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=True
    )
    resultado = await servico.publicar_item(_item_publicavel(), conta="conta_principal")
    assert conector.chamadas == 0
    assert resultado.dry_run is True
    assert resultado.estado == ESTADO_PENDENTE


@pytest.mark.asyncio
async def test_item_nao_aprovado_nao_publishes(repository, tmp_path):
    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False
    )
    resultado = await servico.publicar_item(
        _item_publicavel(status="rascunho"), conta="conta_principal"
    )
    assert resultado.estado != ESTADO_ENVIADO
    assert conector.chamadas == 0


# ===== Limites =====


@pytest.mark.asyncio
async def test_limite_diario_respeitado(repository, tmp_path):
    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False,
        max_por_dia=2,
    )
    for indice in range(2):
        await servico.publicar_item(
            _item_publicavel(id=f"sm-{indice}"), conta="conta_principal"
        )
    assert conector.chamadas == 2

    terceiro = await servico.publicar_item(
        _item_publicavel(id="sm-2"), conta="conta_principal"
    )
    assert terceiro.estado != ESTADO_ENVIADO
    assert conector.chamadas == 2
    assert "limite" in terceiro.motivo.lower() or "diario" in terceiro.motivo.lower()


@pytest.mark.asyncio
async def test_intervalo_minimo_respeitado(repository, tmp_path):
    agora = {"t": 1_700_000_000.0}
    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False,
        intervalo_min_min=60,
        relogio=lambda: agora["t"],
    )
    await servico.publicar_item(_item_publicavel(id="sm-1"), conta="conta_principal")
    assert conector.chamadas == 1

    # 30 min depois: ainda dentro do intervalo mínimo de 60 min.
    agora["t"] += 30 * 60
    segundo = await servico.publicar_item(_item_publicavel(id="sm-2"), conta="conta_principal")
    assert segundo.estado != ESTADO_ENVIADO
    assert conector.chamadas == 1
    assert "intervalo" in segundo.motivo.lower()

    # Passados 60 min: pode.
    agora["t"] += 30 * 60
    terceiro = await servico.publicar_item(_item_publicavel(id="sm-3"), conta="conta_principal")
    assert terceiro.estado == ESTADO_ENVIADO
    assert conector.chamadas == 2


@pytest.mark.asyncio
async def test_janela_de_horario_respeitada(repository, tmp_path):
    # 2023-11-14 22:13:20 UTC — fora da janela 09:00-21:00.
    def relogio() -> float:
        return 1_700_000_000.0

    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False,
        janela="09:00-21:00", relogio=relogio,
    )
    resultado = await servico.publicar_item(_item_publicavel(), conta="conta_principal")
    assert resultado.estado != ESTADO_ENVIADO
    assert conector.chamadas == 0
    assert "janela" in resultado.motivo.lower()


@pytest.mark.asyncio
async def test_janela_permite_dentro_do_horario(repository, tmp_path):
    # 2023-11-14 12:13:20 UTC — dentro de 09:00-21:00.
    def relogio() -> float:
        return 1_699_964_000.0

    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False,
        janela="09:00-21:00", relogio=relogio,
    )
    resultado = await servico.publicar_item(_item_publicavel(), conta="conta_principal")
    assert resultado.estado == ESTADO_ENVIADO
    assert conector.chamadas == 1


# ===== Kill switch =====


@pytest.mark.asyncio
async def test_kill_switch_arquivo_interrompe_a_fila(repository, tmp_path):
    caminho = tmp_path / "PARAR_PUBLICACAO"
    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False
    )
    servico.definir_kill_switch(caminho)

    caminho.write_text("parar", encoding="utf-8")
    resultado = await servico.publicar_item(_item_publicavel(), conta="conta_principal")
    assert resultado.estado != ESTADO_ENVIADO
    assert conector.chamadas == 0
    assert "parar" in resultado.motivo.lower() or "kill" in resultado.motivo.lower()


@pytest.mark.asyncio
async def test_kill_switch_flag_no_config_interrompe(repository, tmp_path):
    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False
    )
    servico.config.parar = True
    resultado = await servico.publicar_item(_item_publicavel(), conta="conta_principal")
    assert resultado.estado != ESTADO_ENVIADO
    assert conector.chamadas == 0


# ===== Idempotência =====


@pytest.mark.asyncio
async def test_mesmo_id_publicacao_nao_publica_duas_vezes(repository, tmp_path):
    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False
    )
    item = _item_publicavel()
    primeiro = await servico.publicar_item(item, conta="conta_principal")
    assert primeiro.estado == ESTADO_ENVIADO
    assert conector.chamadas == 1

    segundo = await servico.publicar_item(item, conta="conta_principal")
    assert segundo.estado != ESTADO_ENVIADO
    assert conector.chamadas == 1
    assert "duplic" in segundo.motivo.lower() or "já foi" in segundo.motivo.lower()


@pytest.mark.asyncio
async def test_idempotencia_sobrevive_a_falha_e_retentativa(repository, tmp_path):
    conector = ConectorFalso(rede=REDE_INSTAGRAM, falhar=True, mensagem="rede fora")
    servico, conector, log = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False,
        conector=conector,
    )
    item = _item_publicavel()
    resultado = await servico.publicar_item(item, conta="conta_principal")
    assert resultado.estado == ESTADO_FALHOU

    # Retentativa com o MESMO id_publicacao: não pode virar post novo.
    conector.falhar = False
    segunda = await servico.publicar_item(item, conta="conta_principal")
    assert segunda.estado != ESTADO_ENVIADO
    assert conector.chamadas == 1


@pytest.mark.asyncio
async def test_retentativa_apos_falha_usa_chave_nova_e_pode_enviar(repository, tmp_path):
    conector = ConectorFalso(rede=REDE_INSTAGRAM, falhar=True, mensagem="rede fora")
    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False,
        conector=conector,
    )
    item = _item_publicavel()
    await servico.publicar_item(item, conta="conta_principal")
    assert conector.chamadas == 1

    # A retentativa explícita (nova tentativa do dono) pode happen.
    conector.falhar = False
    resultado = await servico.retry(resultado_id=None, item=item, conta="conta_principal")
    assert resultado.estado == ESTADO_ENVIADO
    assert conector.chamadas == 2


@pytest.mark.asyncio
async def test_falha_de_rede_agenda_retentativa_com_backoff(repository, tmp_path):
    """Falha de rede não é fim: o item fica falho, com retentativa agendada."""
    agora = {"t": 1_700_000_000.0}
    conector = ConectorFalso(rede=REDE_INSTAGRAM, falhar=True, mensagem="rede fora")
    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False,
        conector=conector, relogio=lambda: agora["t"],
    )
    resultado = await servico.publicar_item(_item_publicavel(), conta="conta_principal")
    assert resultado.estado == ESTADO_FALHOU
    assert "nova tentativa" in resultado.motivo.lower()
    assert conector.chamadas == 1

    # Backoff: ainda não deu a hora, a fila não manda.
    saida = await servico.reprocessar_fila()
    assert not saida
    assert conector.chamadas == 1

    # Passado o backoff (60 s), a fila manda de novo.
    agora["t"] += 61
    saida = await servico.reprocessar_fila()
    assert saida
    assert conector.chamadas == 2


@pytest.mark.asyncio
async def test_retentativa_para_no_teto_de_2(repository, tmp_path):
    """No máximo 2 tentativas (1 original + 1 retentativa)."""
    agora = {"t": 1_700_000_000.0}
    conector = ConectorFalso(rede=REDE_INSTAGRAM, falhar=True, mensagem="rede fora")
    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False,
        conector=conector, relogio=lambda: agora["t"],
    )
    await servico.publicar_item(_item_publicavel(), conta="conta_principal")
    agora["t"] += 61
    await servico.reprocessar_fila()
    assert conector.chamadas == 2

    # Terceira tentativa não acontece: o item esgotou as retentativas.
    agora["t"] += 121
    saida = await servico.reprocessar_fila()
    assert not saida
    assert conector.chamadas == 2


# ===== Afiliado =====


@pytest.mark.asyncio
async def test_afiliado_sem_divulgacao_nao_publica(repository, tmp_path):
    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False
    )
    item = _item_publicavel(eh_afiliado=True)
    item.conteudo["corpo"] = "A VSL roda na Fuzenix. A Órbita (Eduzz) cuida da venda."
    resultado = await servico.publicar_item(item, conta="conta_principal")
    assert resultado.estado != ESTADO_ENVIADO
    assert conector.chamadas == 0


@pytest.mark.asyncio
async def test_afiliado_com_divulgacao_publica(repository, tmp_path):
    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False
    )
    item = _item_publicavel(eh_afiliado=True)
    item.conteudo["corpo"] = "Link de afiliado. A VSL roda na Fuzenix."
    resultado = await servico.publicar_item(item, conta="conta_principal")
    assert resultado.estado == ESTADO_ENVIADO
    assert conector.chamadas == 1


# ===== Mídia =====


@pytest.mark.asyncio
async def test_video_sem_midia_falha_com_status_claro(repository, tmp_path):
    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False
    )
    item = _item_publicavel(formato=FORMATO_VIDEO, midia_path=None)
    resultado = await servico.publicar_item(item, conta="conta_principal")
    assert resultado.estado == ESTADO_FALHOU
    motivo = resultado.motivo.lower()
    assert "midia" in motivo or "mídia" in motivo
    assert conector.chamadas == 0


@pytest.mark.asyncio
async def test_video_com_midia_inexistente_falha(repository, tmp_path):
    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False
    )
    item = _item_publicavel(formato=FORMATO_VIDEO, midia_path=str(tmp_path / "nao_existe.mp4"))
    resultado = await servico.publicar_item(item, conta="conta_principal")
    assert resultado.estado == ESTADO_FALHOU
    motivo = resultado.motivo.lower()
    assert "midia" in motivo or "mídia" in motivo
    # O caminho completo não pode aparecer no motivo (ele vai para o log).
    assert str(tmp_path) not in resultado.motivo
    assert "nao_existe" not in resultado.motivo


@pytest.mark.asyncio
async def test_video_com_midia_existente_publica(repository, tmp_path):
    midia = tmp_path / "video.mp4"
    midia.write_bytes(b"conteudo")
    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False
    )
    item = _item_publicavel(formato=FORMATO_VIDEO, midia_path=str(midia))
    resultado = await servico.publicar_item(item, conta="conta_principal")
    assert resultado.estado == ESTADO_ENVIADO
    assert conector.chamadas == 1


# ===== Log sem segredos =====


@pytest.mark.asyncio
async def test_log_nao_contem_token_nem_segredo(repository, tmp_path):
    servico, conector, log = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False
    )
    servico.definir_credenciais({"instagram_token": "EAAB-super-secreto-123", "outro": "x"})
    await servico.publicar_item(_item_publicavel(), conta="conta_principal")
    texto = log.ler()
    assert "EAAB-super-secreto-123" not in texto
    assert "super-secreto" not in texto
    assert "instagram_token" not in texto


@pytest.mark.asyncio
async def test_log_registra_quando_conta_item_resultado_e_id(repository, tmp_path):
    servico, conector, log = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False
    )
    await servico.publicar_item(_item_publicavel(id="sm-xyz"), conta="conta_principal")
    registros = log.registros()
    assert registros
    registro = registros[-1]
    assert registro["conta"] == "conta_principal"
    assert registro["item_id"] == "sm-xyz"
    assert registro["resultado"]
    assert registro["id_publicacao"]
    assert registro["quando"]


@pytest.mark.asyncio
async def test_status_nao_expoe_segredo(repository, tmp_path):
    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False
    )
    servico.definir_credenciais({"instagram_token": "EAAB-super-secreto-123"})
    status = servico.status()
    texto = json.dumps(status, ensure_ascii=False)
    assert "EAAB-super-secreto-123" not in texto
    assert "super-secreto" not in texto


@pytest.mark.asyncio
async def test_falha_de_rede_nao_vaza_segredo_no_log(repository, tmp_path):
    conector = ConectorFalso(rede=REDE_INSTAGRAM, falhar=True, mensagem="token EAAB-xyz negado")
    servico, conector, log = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False,
        conector=conector,
    )
    servico.definir_credenciais({"instagram_token": "EAAB-super-secreto-123"})
    await servico.publicar_item(_item_publicavel(), conta="conta_principal")
    assert "EAAB-super-secreto-123" not in log.ler()


# ===== Interface mínima =====


@pytest.mark.asyncio
async def test_interface_listar_fila(repository, tmp_path):
    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False
    )
    await servico.publicar_item(_item_publicavel(id="sm-fila"), conta="conta_principal")
    fila = servico.listar_fila()
    assert fila
    assert fila[0]["item_id"] == "sm-fila"


@pytest.mark.asyncio
async def test_interface_aprovar_e_publicar_agora(repository, tmp_path):
    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_MANUAL, dry_run=False
    )
    item = _item_publicavel(status="rascunho")
    pendente = await servico.publicar_item(item, conta="conta_principal")
    assert pendente.estado == ESTADO_PENDENTE

    agora = await servico.publicar_agora(pendente.id, conta="conta_principal")
    assert agora.estado == ESTADO_ENVIADO
    assert conector.chamadas == 1


@pytest.mark.asyncio
async def test_interface_pausar_tudo_e_kill_switch(repository, tmp_path):
    caminho = tmp_path / "PARAR_PUBLICACAO"
    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False
    )
    servico.definir_kill_switch(caminho)
    servico.pausar_tudo()
    resultado = await servico.publicar_item(_item_publicavel(), conta="conta_principal")
    assert resultado.estado != ESTADO_ENVIADO
    assert conector.chamadas == 0
    assert caminho.exists()


@pytest.mark.asyncio
async def test_interface_ver_log(repository, tmp_path):
    servico, conector, log = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False
    )
    await servico.publicar_item(_item_publicavel(), conta="conta_principal")
    historico = servico.ver_log(limite=10)
    assert historico
    assert historico[-1]["conta"] == "conta_principal"


# ===== Módulo sem rede =====


@pytest.mark.asyncio
async def test_modulo_publicacao_funciona_sem_rede(repository, tmp_path):
    servico, conector, _ = _servico_publicacao(
        repository, tmp_path, modo=MODO_AUTOMATICO, auto_confirmado=True, dry_run=False
    )
    resultado = await servico.publicar_item(_item_publicavel(), conta="conta_principal")
    assert resultado.estado == ESTADO_ENVIADO
    assert servico.status()["total"] >= 1


def test_publicacao_nao_importa_nada_de_rede():
    import ast

    import escritorio.publicacao.servico as servico_mod

    fonte = Path(servico_mod.__file__).read_text(encoding="utf-8")
    arvore = ast.parse(fonte)
    importados: set[str] = set()
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            importados.update(alias.name.split(".")[0] for alias in no.names)
        elif isinstance(no, ast.ImportFrom) and no.module:
            importados.add(no.module.split(".")[0])

    for biblioteca in ("httpx", "requests", "urllib", "socket", "aiohttp"):
        assert biblioteca not in importados, f"{biblioteca} importado no serviço"


def test_estados_de_publicacao_sao_completos():
    assert ESTADO_PENDENTE
    assert ESTADO_ENVIADO
    assert ESTADO_FALHOU
    assert ESTADO_BLOQUEADO
    assert StatusPublicacao is not None


# ===== Interface de linha de comando =====


def test_cli_expõe_a_interface_minima():
    from escritorio.publicacao.cli import main

    assert callable(main)


def test_cli_aceita_as_ações_da_interface_minima():
    import inspect

    from escritorio.publicacao import cli

    fonte = inspect.getsource(cli)
    for acao in ("fila", "log", "status", "pausar", "retomar"):
        assert f'"{acao}"' in fonte or f"'{acao}'" in fonte


def test_cli_nao_publica_de_verdade():
    """A CLI usa o conector esqueleto do Instagram, sem transporte HTTP."""
    import ast

    from escritorio.publicacao import cli

    fonte = Path(cli.__file__).read_text(encoding="utf-8")
    arvore = ast.parse(fonte)
    importados: set[str] = set()
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            importados.update(alias.name.split(".")[0] for alias in no.names)
        elif isinstance(no, ast.ImportFrom) and no.module:
            importados.add(no.module.split(".")[0])

    for biblioteca in ("httpx", "requests", "urllib", "socket"):
        assert biblioteca not in importados


def test_config_publicacao_do_projeto_e_manual_e_dry_run():
    """O config versionado no projeto é seguro por padrão."""
    from escritorio.publicacao.config import CAMINHO_PADRAO

    config = carregar_config_publicacao(CAMINHO_PADRAO)
    assert config.modo_padrao == MODO_MANUAL
    assert config.dry_run is True
    assert config.conector_padrao == REDE_INSTAGRAM
    assert config.contas
    for conta in config.contas:
        assert conta.modo == MODO_MANUAL
        assert conta.auto_confirmado is False


def test_config_publicacao_do_projeto_nao_tem_segredo():
    from escritorio.publicacao.config import CAMINHO_PADRAO

    texto = CAMINHO_PADRAO.read_text(encoding="utf-8").casefold()
    for segredo in ("token:", "secret:", "password:", "senha:"):
        assert segredo not in texto


def test_config_publicacao_do_projeto_tem_requisitos_da_api():
    """O config registra os limites que a documentação oficial exige."""
    from escritorio.publicacao.config import CAMINHO_PADRAO

    config = carregar_config_publicacao(CAMINHO_PADRAO)
    conta = config.contas[0]
    assert conta.rede == REDE_INSTAGRAM
    assert conta.max_por_dia > 0
    assert conta.intervalo_min_min > 0
    assert conta.janela


def test_requisitos_da_api_do_instagram_estao_documentados():
    """Os requisitos lidos na documentação oficial ficam no código."""
    from escritorio.publicacao import conectores

    fonte = Path(conectores.__file__).read_text(encoding="utf-8")
    for requisito in (
        "instagram_content_publish",
        "profissional",
        "servidor público",
        "container",
        "media_publish",
        "100 posts",
    ):
        assert requisito.casefold() in fonte.casefold(), f"requisito ausente: {requisito}"


def test_limite_diario_do_instagram_bate_com_a_documentacao():
    from escritorio.publicacao.conectores import LIMITE_DIARIO_INSTAGRAM

    assert LIMITE_DIARIO_INSTAGRAM == 100
