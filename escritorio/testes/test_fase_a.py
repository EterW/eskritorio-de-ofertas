"""FASE A — regressões dos bugs encontrados na auditoria.

Nenhum teste faz rede: provedores são falsos (FakeProvedor) ou têm o
OllamaClient mockado.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import time
from types import SimpleNamespace

import pytest

from escritorio.ia.client import OllamaClient
from escritorio.ia.director import DirectorService
from escritorio.ia.hardware import HardwareProfile
from escritorio.ia.provedores import CarteiraCreditos, ClaudeCodeProvedor, OllamaProvedor
from escritorio.ia.provedores.base import (
    ProvedorIA,
    ProvedorIndisponivel,
    RespostaIA,
    RespostaInvalida,
    SemIADisponivel,
    StatusProvedor,
)
from escritorio.ia.schemas import DirectorReply
from escritorio.orquestrador.agents import (
    AGENT_DEFINITIONS,
    AGENT_POSITIONS,
    OFFICE_BOUNDS,
    REAL_AGENT_IDS,
    contar_agentes,
)

RESPOSTA_JSON = json.dumps({"resposta": "Oi, dono.", "acao": "RESPONDER", "fase": 1})


class FakeProvedor(ProvedorIA):
    """Provedor controlável: online/offline e comportamento de resposta."""

    def __init__(self, pid: str, categoria: str = "credito_api", *, online: bool = True,
                 erro: Exception | None = None, motivo: str = "OK") -> None:
        self.id = pid
        self.nome_exibicao = pid
        self.categoria = categoria
        self.online = online
        self.erro = erro
        self.motivo = motivo
        self.chamadas = 0
        self.modelo = f"{pid}-modelo"

    async def responder(self, mensagens, *, sistema, max_tokens, json_schema=None, timeout=60):
        self.chamadas += 1
        if self.erro is not None:
            raise self.erro
        return RespostaIA(texto=RESPOSTA_JSON, provedor=self.id, modelo=self.modelo,
                          latencia_ms=5, tokens_entrada=1, tokens_saida=1, custo_unidades=1.0)

    async def verificar(self):
        return StatusProvedor(online=self.online, motivo=self.motivo if not self.online else "OK",
                              latencia_ms=1, modelo=self.modelo)


def _settings(temp_settings, **mudancas):
    return dataclasses.replace(temp_settings, **mudancas)


async def _carteira(repository, settings, provedores):
    carteira = CarteiraCreditos(repository, settings, provedores)
    await carteira.inicializar()
    return carteira


MSG = [{"role": "user", "content": "me traga ofertas"}]


# ===== A2: contradição do Ollama =====

def test_ollama_sem_registro_de_saldo_responde(repository, temp_settings):
    """Regressão: 'ollama' fora de ia_saldos fazia a carteira pular o Ollama em silêncio."""
    assert "ollama" not in temp_settings.ia_saldos
    ollama = FakeProvedor("ollama", "gratuito_local")

    async def cenario():
        carteira = await _carteira(repository, temp_settings, {"ollama": ollama})
        return await carteira.escolher_e_executar(MSG, sistema="s", max_tokens=10)

    resposta = asyncio.run(cenario())
    assert resposta.provedor == "ollama"
    assert ollama.chamadas == 1


def test_ollama_nunca_vira_reserva_mesmo_com_saldo_zerado(repository, temp_settings):
    """Gratuito local não tem saldo nem limiar, mesmo se alguém configurar um."""
    saldos = dict(temp_settings.ia_saldos)
    saldos["ollama"] = {"unidade": "requisicoes", "saldo_inicial": 0, "periodo_reset": "nunca",
                        "hora_reset": "00:00", "limiar_troca": {"valor": 5, "tipo": "unidades"}}
    settings = _settings(temp_settings, ia_saldos=saldos)
    ollama = FakeProvedor("ollama", "gratuito_local")

    async def cenario():
        carteira = await _carteira(repository, settings, {"ollama": ollama})
        info = await carteira.obter_estado_provedor("ollama")
        resposta = await carteira.escolher_e_executar(MSG, sistema="s", max_tokens=10)
        return info, resposta

    info, resposta = asyncio.run(cenario())
    assert info.controla_saldo is False
    assert info.status in ("pronto", "ativo")
    assert resposta.provedor == "ollama"


def test_nuvens_desabilitadas_e_ollama_online_responde_pelo_director(repository, temp_settings, monkeypatch):
    """Caminho completo do chat do Diretor com OllamaClient mockado (sem rede)."""

    async def fake_list_models(self):
        return ["qwen3:4b-instruct"]

    async def fake_chat_json(self, model, messages, **kwargs):
        return DirectorReply(resposta="Oi, dono.", acao="RESPONDER", fase=1)

    monkeypatch.setattr(OllamaClient, "list_models", fake_list_models)
    monkeypatch.setattr(OllamaClient, "chat_json", fake_chat_json)

    detector = SimpleNamespace()

    async def detect_async():
        return HardwareProfile(ram_gb=16.0, vram_gb=0.0, gpu_name="", recommended_model="",
                               selected_model="", source="teste")

    detector.detect_async = detect_async
    service = DirectorService(repository, temp_settings, detector=detector)

    async def cenario():
        health = await service.initialize()
        reply = await service.respond("me traga ofertas")
        return health, reply

    health, reply = asyncio.run(cenario())
    assert health.online is True, health.message
    assert "Ollama" in health.message
    assert reply.resposta == "Oi, dono."
    assert service.ultimo_provedor == "ollama"


def test_resposta_invalida_passa_para_o_proximo(repository, temp_settings):
    """Regressão: 'RespostaInvalida' não estava importado; qualquer falha virava NameError."""
    settings = _settings(temp_settings, ia_provedores_habilitados=["groq", "ollama"])
    groq = FakeProvedor("groq", erro=RespostaInvalida("JSON quebrado"))
    ollama = FakeProvedor("ollama", "gratuito_local")

    async def cenario():
        carteira = await _carteira(repository, settings, {"groq": groq, "ollama": ollama})
        trocas = []
        carteira.on_troca(lambda de, para, motivo, msg: trocas.append(msg))
        resposta = await carteira.escolher_e_executar(MSG, sistema="s", max_tokens=10)
        return resposta, trocas

    resposta, trocas = asyncio.run(cenario())
    assert groq.chamadas == 1
    assert resposta.provedor == "ollama"
    assert trocas and "Groq → Ollama" in trocas[0]


def test_erro_inesperado_nao_derruba_o_roteador(repository, temp_settings):
    settings = _settings(temp_settings, ia_provedores_habilitados=["groq", "ollama"])
    groq = FakeProvedor("groq", erro=KeyError("campo"))
    ollama = FakeProvedor("ollama", "gratuito_local")

    async def cenario():
        carteira = await _carteira(repository, settings, {"groq": groq, "ollama": ollama})
        return await carteira.escolher_e_executar(MSG, sistema="s", max_tokens=10)

    assert asyncio.run(cenario()).provedor == "ollama"


def test_sem_ia_explica_o_motivo_de_cada_provedor(repository, temp_settings):
    provedores = {
        "groq": FakeProvedor("groq"),
        "cloudflare": FakeProvedor("cloudflare"),
        "claude_code": FakeProvedor("claude_code", "assinatura"),
        "ollama": FakeProvedor("ollama", "gratuito_local", online=False,
                               motivo="modelo qwen3:4b não instalado (rode: ollama pull qwen3:4b)"),
    }

    async def cenario():
        carteira = await _carteira(repository, temp_settings, provedores)
        await carteira.escolher_e_executar(MSG, sistema="s", max_tokens=10)

    with pytest.raises(SemIADisponivel) as info:
        asyncio.run(cenario())
    texto = str(info.value)
    assert texto.startswith("Sem IA agora:")
    assert "Groq desabilitado" in texto
    assert "Cloudflare desabilitado" in texto
    assert "Claude Code desabilitado" in texto
    assert "Ollama: modelo qwen3:4b não instalado (rode: ollama pull qwen3:4b)" in texto


def test_troca_preventiva_no_ultimo_da_fila_nao_quebra(repository, temp_settings):
    """Regressão: ordem[index + 1] dava IndexError quando o provedor em reserva era o último."""
    settings = _settings(temp_settings, ia_provedores_habilitados=["groq"],
                         roteamento_ia={"chat_diretor": ["groq"]})
    groq = FakeProvedor("groq")

    async def cenario():
        carteira = await _carteira(repository, settings, {"groq": groq})
        await carteira.atualizar_saldo_manual("groq", 3)  # abaixo do limiar 5
        await carteira.escolher_e_executar(MSG, sistema="s", max_tokens=10)

    with pytest.raises(SemIADisponivel) as info:
        asyncio.run(cenario())
    assert "reserva" in str(info.value)
    assert groq.chamadas == 0


def test_limite_atingido_coloca_em_cooldown(repository, temp_settings):
    from escritorio.ia.provedores.base import LimiteAtingido

    settings = _settings(temp_settings, ia_provedores_habilitados=["groq", "ollama"])
    groq = FakeProvedor("groq", erro=LimiteAtingido("429"))
    ollama = FakeProvedor("ollama", "gratuito_local")

    async def cenario():
        carteira = await _carteira(repository, settings, {"groq": groq, "ollama": ollama})
        await carteira.escolher_e_executar(MSG, sistema="s", max_tokens=10)
        info = await carteira.obter_estado_provedor("groq")
        await carteira.escolher_e_executar(MSG, sistema="s", max_tokens=10)
        return info

    info = asyncio.run(cenario())
    assert info.status == "cooldown"
    assert groq.chamadas == 1  # na 2ª chamada o Groq em cooldown nem é tentado


def test_preferencias_persistem(repository, temp_settings):
    provedores = {"groq": FakeProvedor("groq"), "ollama": FakeProvedor("ollama", "gratuito_local")}

    async def cenario():
        carteira = await _carteira(repository, temp_settings, provedores)
        await carteira.fixar_provedor("groq")
        await carteira.reordenar_fila(["ollama", "groq"])
        nova = await _carteira(repository, temp_settings, provedores)
        return nova

    nova = asyncio.run(cenario())
    assert nova.modo == "manual"
    assert nova.fixado == "groq"
    assert "groq" in nova.habilitados
    assert nova.ordem[:2] == ["ollama", "groq"]


def test_saude_e_roteador_concordam(repository, temp_settings):
    """Fonte única: se o roteador recusa, a saúde não pode dizer 'pronta'."""
    ollama = FakeProvedor("ollama", "gratuito_local", online=False, motivo="não está rodando (abra o Ollama)")
    service = DirectorService(repository, temp_settings)

    async def cenario():
        from escritorio.ia.provedores import RoteadorIA

        service._roteador = RoteadorIA(repository, temp_settings, {"ollama": ollama})
        await service._roteador.inicializar()
        offline = await service.atualizar_saude()
        offline_msg, offline_ok = offline.message, offline.online
        ollama.online = True
        service._roteador.carteira._invalidar_status("ollama")
        online = await service.atualizar_saude()
        return offline_ok, offline_msg, online.online, online.message

    off_ok, off_msg, on_ok, on_msg = asyncio.run(cenario())
    assert off_ok is False
    assert "Ollama: não está rodando" in off_msg
    assert on_ok is True
    assert "IA pronta: Ollama" in on_msg


def test_erro_repetido_vira_contador(repository, temp_settings):
    service = DirectorService(repository, temp_settings)
    antes = len(repository.recent_chat_messages())
    primeira = service._registrar_fallback("Sem IA agora: Ollama: não está rodando")
    segunda = service._registrar_fallback("Sem IA agora: Ollama: não está rodando")
    assert "(×2)" in segunda.resposta
    assert "(×" not in primeira.resposta
    assert len(repository.recent_chat_messages()) == antes + 1


def test_ui_chat_agrupa_erro_repetido():
    from escritorio.ui.app import OfficeApp

    fake = SimpleNamespace(messages=[])
    erro = "Não consegui responder. Sem IA agora: Ollama: não está rodando"
    OfficeApp._add_assistant_message(fake, erro, local=False)
    fake.messages.append({"role": "user", "content": "opa"})
    OfficeApp._add_assistant_message(fake, erro + " (×2)", local=False)
    assistentes = [m for m in fake.messages if m["role"] == "assistant"]
    assert len(assistentes) == 1
    assert assistentes[0]["content"].endswith("(×2)")
    assert fake.messages[-1]["role"] == "assistant"


def test_ollama_escolhe_modelo_quando_abre_depois_do_app():
    """Se o Ollama estava fechado no boot, o modelo ficava vazio para sempre."""
    provedor = OllamaProvedor()
    provedor.set_model("", recomendado="qwen3:4b")

    async def fake_list():
        return ["llama3.2:3b", "qwen3:4b-instruct"]

    provedor.client.list_models = fake_list  # type: ignore[method-assign]
    status = asyncio.run(provedor.verificar())
    assert status.online is True
    assert provedor.modelo == "qwen3:4b-instruct"


# ===== Outros bugs da auditoria =====

def test_claude_code_rate_limit_nao_quebra():
    """Regressão: os limites iam para os campos de LISTA da dataclass (TypeError)."""
    provedor = ClaudeCodeProvedor(cli_path="claude", max_por_hora=2, max_por_dia=5)

    async def cenario():
        primeiro = await provedor._rate_limit.verificar_e_registrar()
        segundo = await provedor._rate_limit.verificar_e_registrar()
        terceiro = await provedor._rate_limit.verificar_e_registrar()
        return primeiro, segundo, terceiro

    primeiro, segundo, terceiro = asyncio.run(cenario())
    assert primeiro is None and segundo is None
    assert terceiro is not None  # 3ª chamada na mesma hora passa do limite de 2


def test_plan_history_funciona(repository):
    from escritorio.orquestrador.planner import PlannerService

    repository.set_state("plano-2026-11-25", {"day": "2026-11-25"})
    repository.set_state("plano-2026-11-26", {"day": "2026-11-26"})
    repository.set_state("plano-atual", {"day": "2026-11-26"})
    planner = PlannerService.__new__(PlannerService)
    planner.repository = repository
    historico = planner.plan_history()
    assert [p["day"] for p in historico] == ["2026-11-26", "2026-11-25"]


# ===== A3: agente fora da tela =====

def test_todo_agente_tem_posto_dentro_do_escritorio():
    x_min, y_min, x_max, y_max = OFFICE_BOUNDS
    ids = [item["id"] for item in AGENT_DEFINITIONS]
    assert len(ids) == len(set(ids))
    for agent_id in [*ids, *REAL_AGENT_IDS]:
        assert agent_id in AGENT_POSITIONS, f"{agent_id} sem posto (caía em (0, 0))"
        x, y = AGENT_POSITIONS[agent_id]
        assert x_min <= x <= x_max and y_min <= y <= y_max, f"{agent_id} fora: {(x, y)}"


def test_snapshot_nao_tem_agente_fora_do_escritorio(repository, temp_settings, monkeypatch):
    import queue

    from escritorio.orquestrador.orchestrator import OfficeOrchestrator

    async def fake_list_models(self):
        return []

    monkeypatch.setattr(OllamaClient, "list_models", fake_list_models)
    events: queue.Queue = queue.Queue()
    orchestrator = OfficeOrchestrator(repository, temp_settings, events)
    assert orchestrator.start(timeout=5)
    try:
        snapshot = None
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and snapshot is None:
            try:
                event = events.get(timeout=0.1)
            except queue.Empty:
                continue
            if event.type == "snapshot":
                snapshot = event.data
        assert snapshot is not None
        x_min, y_min, x_max, y_max = OFFICE_BOUNDS
        margem = 40  # simulados andam um pouco em volta do posto
        for agente in snapshot["agents"]:
            assert x_min - margem <= agente["x"] <= x_max + margem, agente
            assert y_min - margem <= agente["y"] <= y_max + margem, agente
        analista = next(a for a in snapshot["agents"] if a["id"] == "analista_metricas")
        assert analista["name"] == "Analista"
    finally:
        orchestrator.stop()


# ===== A4: contagem honesta =====

def test_contagem_honesta_de_agentes():
    agentes = [
        {"status": "TRABALHANDO", "paused": False},
        {"status": "REUNIÃO", "paused": False},
        {"status": "ESPERANDO APROVAÇÃO", "paused": False},
        {"status": "ESPERANDO APROVAÇÃO", "paused": False},
        {"status": "PARADO", "paused": False},
        {"status": "TRABALHANDO", "paused": True},
        {"status": "ERRO", "paused": False},
    ]
    assert contar_agentes(agentes) == {"active_agents": 2, "waiting_agents": 2, "stopped_agents": 3}


def test_provedor_indisponivel_continua_compativel():
    """SemIADisponivel é um ProvedorIndisponivel: quem já tratava o erro continua tratando."""
    assert issubclass(SemIADisponivel, ProvedorIndisponivel)
