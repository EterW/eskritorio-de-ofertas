"""Captura headless das telas REAIS do app (SDL dummy).

Padrão: a interface nova (``Aplicacao``) em 1280x720, 1600x900 e 1920x1080,
pelo mesmo caminho do loop (superfície base → escala → blit na janela). Com
``--classico``, a interface antiga (OfficeApp) como antes.
PNGs em relatorios/ui_screenshots/. Não altera código do app nem a config real.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import pygame  # noqa: E402

from escritorio.config.settings import get_settings  # noqa: E402
from escritorio.ui import tema  # noqa: E402
from escritorio.ui.app import OfficeApp  # noqa: E402
from escritorio.ui.tema import BASE_HEIGHT, BASE_WIDTH  # noqa: E402

OUT = ROOT / "relatorios" / "ui_screenshots"
# Pasta temporária DENTRO do projeto (ignorada pelo git): o caminho aparece nas capturas
# e não pode mostrar o nome do usuário do Windows (pasta Temp do perfil).
TMP_CAPTURA = ROOT / ".captura_tmp"


def pasta_temporaria() -> Path:
    TMP_CAPTURA.mkdir(exist_ok=True)
    return TMP_CAPTURA

SNAPSHOT = {
    "agents": [
        {"id": "diretor", "name": "Diretor", "role": "Orquestrador", "status": "TRABALHANDO",
         "current_task": "Lendo o pedido do dono", "last_action": "Chat recebido", "x": 755, "y": 505,
         "paused": False},
        {"id": "minerador", "name": "Minerador", "role": "Ofertas em alta", "status": "TRABALHANDO",
         "current_task": "Varrendo a Biblioteca de Anuncios", "last_action": "12 anuncios coletados",
         "x": 120, "y": 290, "paused": False},
        {"id": "tendencias", "name": "Tendencias", "role": "Nichos e sinais", "status": "REUNIAO",
         "current_task": "Revisando nichos", "last_action": "Top 5 niches", "x": 225, "y": 335, "paused": False},
        {"id": "funil", "name": "Funil", "role": "Analise de pagina", "status": "ESPERANDO APROVACAO",
         "current_task": "Aguardando o dono", "last_action": "3 links de checkout", "x": 330, "y": 375,
         "paused": False},
        {"id": "numeros", "name": "Numeros", "role": "CPC, CPA e ROAS", "status": "TRABALHANDO",
         "current_task": "Calculando margem", "last_action": "ROAS 2.4", "x": 435, "y": 415, "paused": False},
        {"id": "verificador", "name": "Verificador", "role": "Validade e golpes", "status": "PARADO",
         "current_task": "Ocioso", "last_action": "Nada a fazer", "x": 540, "y": 455, "paused": True},
        {"id": "clonador", "name": "Clonador", "role": "Criativos originais", "status": "TRABALHANDO",
         "current_task": "Escrevendo criativo", "last_action": "3 variacoes", "x": 185, "y": 455, "paused": False},
        {"id": "professor", "name": "Professor", "role": "Trafego e teste", "status": "TRABALHANDO",
         "current_task": "Montando teste de 7 dias", "last_action": "Plano pronto", "x": 310, "y": 500,
         "paused": False},
        {"id": "tesoureiro", "name": "Tesoureiro", "role": "Caixa e meta", "status": "TRABALHANDO",
         "current_task": "Conferindo saldo", "last_action": "Meta 32%", "x": 435, "y": 540, "paused": False},
        {"id": "compliance", "name": "Compliance", "role": "Politicas e direitos", "status": "ERRO",
         "current_task": "Falhou ao checar", "last_action": "Timeout na fonte", "x": 560, "y": 575, "paused": False},
        {"id": "mensageiro", "name": "Mensageiro", "role": "Telegram e Discord", "status": "ESPERANDO APROVACAO",
         "current_task": "2 mensagens na fila", "last_action": "Aguardando envio", "x": 555, "y": 300, "paused": False},
        {"id": "arquivista", "name": "Arquivista", "role": "Historico e briefings", "status": "PARADO",
         "current_task": "Ocioso", "last_action": "Arquivado", "x": 175, "y": 565, "paused": True},
        {"id": "analista_metricas", "name": "Analista", "role": "Metricas e ROAS", "status": "TRABALHANDO",
         "current_task": "Lendo CSV", "last_action": "8 dias lidos", "x": 440, "y": 300, "paused": False},
        {"id": "social", "name": "Social", "role": "Roteiros e posts", "status": "TRABALHANDO",
         "current_task": "Gerando roteiro", "last_action": "Legenda pronta", "x": 505, "y": 365, "paused": False},
        {"id": "radar", "name": "Radar", "role": "Reclamações", "status": "TRABALHANDO",
         "current_task": "Lendo reclamações no Reclame Aqui", "last_action": "3 reclamações lidas", "x": 225,
         "y": 245, "paused": False},
    ],
    "counters": {
        "active_agents": 7,
        "offers_found_today": 12,
        "validated_offers": 5,
        "month_profit": 640.0,
        "gasto_hoje": 23.5,
        "cpa_7d": 18.2,
        "roas_7d": 2.4,
        "leads_por_etapa": {"lead": 9, "carrinho": 4},
    },
    "cash": {"pocket": 150.0, "receivable": 380.0, "available": 510.0},
    "health": {"message": "Ollama local pronto (qwen3:4b-instruct)", "online": True,
               "selected_model": "qwen3:4b-instruct"},
    "state": "OPERATIVO",
    "mode": "DEMONSTRACAO",
    "bot": "DESCONECTADO",
    "internet": "LOCAL",
    "monthly_goal": 2000.0,
    "pipeline": {
        "cash": {"pocket": 150.0, "receivable": 380.0, "available": 510.0},
        "goal": {"percent": 32.0},
        "offers": [
            {"id": "abc123", "name": "Curso de Marketing para Infoprodutores [SIMULADO]", "niche": "marketing",
             "price": 197.0, "commission": 88.0, "score": 82, "status": "VALIDADA"},
            {"id": "def456", "name": "Planilha de Controle Financeiro [SIMULADO]", "niche": "financas",
             "price": 47.0, "commission": 18.0, "score": 61, "status": "VALIDADA"},
            {"id": "ghi789", "name": "Mentoria de Carreira", "niche": "carreira",
             "price": 497.0, "commission": 120.0, "score": 44, "status": "REVISAR"},
        ],
        "test": {
            "test_id": "t-001", "offer_id": "abc123", "day": 3, "total_days": 7,
            "spent": 42.0, "pocket_cap": 150.0, "status": "EM_ANDAMENTO",
            "decision_day_2": "CONTINUAR", "decision_day_4": None, "decision_day_7": None,
        },
    },
    "messenger": {
        "connected": False,
        "enabled": True,
        "channels": [
            {"channel": "telegram", "configured": False, "enabled": False,
             "detail": "Faltam TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID", "destination_masked": ""},
            {"channel": "discord", "configured": True, "enabled": True,
             "detail": "Webhook configurado", "destination_masked": "***"},
        ],
        "stats": {"PENDENTE": 2, "ENVIADA": 5, "FALHOU": 0, "BLOQUEADA": 0, "total": 7},
    },
    "plan": {
        "day": "2026-11-25", "date": "2026-11-25", "task_count": 11,
        "briefing": "Colete 8 ofertas, valide o funil e mantenha o teto de R$ 150 no teste.",
        "tasks": [],
    },
    "data_sources": {"meta": True, "hotmart_api": False, "serpapi": False, "public": True},
    "feed": [
        "Minerador: 12 anuncios novos na Biblioteca",
        "Tesoureiro: meta do mes em 32%",
    ],
}


def capturar_classico() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    settings = settings_temporarias(Path(tempfile.mkdtemp(prefix="captura_classica_", dir=pasta_temporaria())))
    app = OfficeApp(settings)

    pygame.init()
    pygame.font.init()
    app._create_window()
    app.snapshot = dict(SNAPSHOT)
    app.messages = [
        {"role": "user", "content": "/coletar 8"},
        {"role": "assistant", "content": "Coleta concluida: 8 ofertas, 5 validadas."},
    ]

    def salvar(nome: str) -> None:
        # Reproduz o final do loop real: base_surface -> escala -> window -> pygame_gui.
        if app.window is not None and app.manager is not None:
            app.manager.update(0.016)
            tamanho = (int(BASE_WIDTH * app.scale), int(BASE_HEIGHT * app.scale))
            if tamanho == app.base_surface.get_size():
                scaled = app.base_surface
            else:
                scaled = pygame.transform.smoothscale(app.base_surface, tamanho)
            app.window.fill(tema.COR["fundo"])
            app.window.blit(scaled, app._offset)
            app.manager.draw_ui(app.window)
            pygame.display.flip()
            pygame.image.save(app.window, str(OUT / f"{nome}.png"))
        else:
            pygame.image.save(app.base_surface, str(OUT / f"{nome}.png"))
        print(f"  -> {nome}.png")

    # 1. Tela principal (Escritorio + painel + chat)
    app._draw(None)
    salvar("01_escritorio")

    # 2. Aba Ofertas
    app.estado_painel.aba = "ofertas"
    app._draw(None)
    salvar("02_aba_ofertas")

    # 3. Aba Funil
    app.estado_painel.aba = "funil"
    app._draw(None)
    salvar("03_aba_funil")

    # 4. Aba IA
    app.estado_painel.aba = "ia"
    app._draw(None)
    salvar("04_aba_ia")

    # 5. Aba Mensageiro
    app.estado_painel.aba = "mensageiro"
    app._draw(None)
    salvar("05_aba_mensageiro")

    # 6. Volta ao Resumo + cartao de agente selecionado
    app.estado_painel.aba = "visao"
    app.selected_id = "minerador"
    app._set_overlay_buttons_visible(True)
    app._draw(None)
    salvar("06_cartao_agente")
    # 7. Menu de IA (chip do topo)
    app.estado_painel.menu_ia = True
    app._draw(None)
    app.estado_painel.menu_ia = False
    salvar("07_menu_ia")

    # 8. Linha do tempo (contador do topo)
    app.estado_painel.linha_tempo = True
    app._draw(None)
    app.estado_painel.linha_tempo = False
    salvar("08_linha_tempo")

    # 9. Painel de squads
    app.squads_aberto = True
    app._draw(None)
    app.squads_aberto = False
    salvar("09_squads")

    # 10. Resultado de procedimento (relatorio de margem)
    app.resultado = ("Margem da melhor oferta: Curso de Marketing para Infoprodutores (SIMULADA)",
                     "ticket: R$ 197,00\ncomissao: R$ 88,00\ntaxas: 8,0%\n"
                     "margem antes do anuncio: R$ 93,26\nCPA de equilibrio: R$ 93,26\n"
                     "ROAS de equilibrio: 2,11x")
    app._draw(None)
    app.resultado = None
    salvar("10_resultado")

    # 11. Ajuda
    app.ajuda_aberta = True
    app._draw(None)
    app.ajuda_aberta = False
    salvar("11_ajuda")

    # 12. Toast
    app.toast_message = "Coleta concluida: 12 oferta(s), 5 validada(s), 7 rejeitada(s)."
    app.toast_tone = "ok"
    app.toast_until = 1e12
    app._draw(None)
    salvar("12_toast")

    # 13. Pergunta de troca de IA
    app.pergunta_troca = {
        "para": "qwen3:8b",
        "texto": "O modelo novo esta pronto. Trocar agora?",
        "atual": "qwen3:4b-instruct",
    }
    app._draw(None)
    app.pergunta_troca = None
    salvar("13_pergunta_troca")

    # 14. Chat com historico longo (teste de corte/rolagem)
    app.messages = [
        {"role": "user", "content": "Analise a oferta de curso de marketing e me diga se vale testar"},
        {"role": "assistant", "content": "Analisei. Score 82. Ticket 197. Commission 88. "
                                        "Margem antes do anuncio R$ 93,26. Vale testar com teto de R$ 150. "
                                        "Recomendo 3 criativos e checkpoint no dia 2."},
        {"role": "user", "content": "/teste abc123"},
        {"role": "assistant", "content": "Teste de 7 dias aberto para a oferta abc123. "
                                        "Teto total R$ 150, limite diario R$ 50. Dia 1 sem gasto."},
    ]
    app._draw(None)
    salvar("14_chat_cheio")

    # 15. Janela redimensionada estreita (responsividade)
    app._ajustar_a_janela(1000, 620)
    app._draw(None)
    salvar("15_janela_estreita")

    pygame.quit()
    print(f"capturas em {OUT}")
    return 0


RESOLUCOES = ((1280, 720), (1600, 900), (1920, 1080))
DT = 1 / 60
MENSAGENS_CHAT = (("voce", "Como estão as ofertas hoje?"),
                  ("diretor", "Duas análises prontas: uma VALE TESTAR e uma DADOS INSUFICIENTES. "
                              "O relatório completo está em Relatórios."))


LIMITE_ANALISE_S = 20.0

# Relatórios de exemplo para a tela Relatórios: a captura nunca lê a pasta real do dono
# (ela aparece em imagens publicadas e pode revelar ofertas que ele está estudando).
RELATORIOS_EXEMPLO: tuple[tuple[str, str, str | None], ...] = (
    ("ofertas/oferta-exemplo.test_2026-12-02", "# Oferta de exemplo", "TESTAR COM CAUTELA"),
    ("ofertas/curso-demo.test_2026-12-01", "# Curso demo", "VALE TESTAR"),
    ("ofertas/produto-ficticio.test_2026-11-30", "# Produto fictício", "DADOS INSUFICIENTES"),
    ("radar/2026-12-02", "# Radar de exemplo", None),
    ("social_media/social-media-video-exemplo", "# Roteiro de exemplo", None),
    ("relatorio-diario-exemplo", "# Relatório diário de exemplo", None),
)


def settings_temporarias(pasta: Path) -> object:
    """Settings que apontam só para a pasta temporária (banco, dados, logs e relatórios)."""
    import dataclasses
    import json

    relatorios = pasta / "relatorios"
    (pasta / "dados").mkdir(parents=True, exist_ok=True)
    for nome, titulo, classe in RELATORIOS_EXEMPLO:
        md = relatorios / f"{nome}.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text(f"{titulo}\n\nConteúdo fictício para captura de tela.\n", encoding="utf-8")
        if classe:
            md.with_suffix(".json").write_text(json.dumps({"veredito": {"classe": classe}}), encoding="utf-8")
    return dataclasses.replace(get_settings(), project_dir=pasta, data_dir=pasta / "dados",
                               reports_dir=relatorios, db_path=pasta / "dados" / "captura.db",
                               log_path=pasta / "dados" / "captura.log")


def _montar_nova(pasta: Path, tamanho: tuple[int, int]) -> object:
    import shutil

    from escritorio.servicos.agentes import MensagemChat
    from escritorio.servicos.container import criar_servicos
    from escritorio.ui.aplicacao import Aplicacao

    config = pasta / "config"
    config.mkdir(exist_ok=True)
    for nome in ("estimativas.yaml", "fontes_ofertas.yaml", "radar_reclamacoes.yaml"):
        shutil.copy(ROOT / "config" / nome, config / nome)
    servicos = criar_servicos(settings_temporarias(pasta), com_orquestrador=False, pasta_config=config)
    servicos.agentes.estado.snapshot = {**SNAPSHOT, "agents": [dict(a) for a in SNAPSHOT["agents"]]}
    servicos.agentes.estado.mensagens = [MensagemChat(a, t) for a, t in MENSAGENS_CHAT]
    app = Aplicacao(servicos, caminho_prefs=pasta / "prefs.json", caminho_log=pasta / "app.log",
                    copiar=lambda texto: True, colar=lambda: "")
    app.abrir(tamanho)
    return app


def _passos_nova() -> list[tuple[str, Callable[[object], None]]]:
    def ir(tela: str) -> Callable[[object], None]:
        return lambda app: app.ir_para(tela)  # type: ignore[attr-defined]

    def selecionar(app: object) -> None:
        app.ir_para("escritorio")  # type: ignore[attr-defined]
        app.telas["escritorio"].selecionado = "minerador"  # type: ignore[attr-defined]

    def chat(app: object) -> None:
        app.ir_para("ofertas")  # type: ignore[attr-defined]
        app.prefs.chat_aberto = True  # type: ignore[attr-defined]

    def resultado(app: object) -> None:
        app.prefs.chat_aberto = False  # type: ignore[attr-defined]
        _analisar_pagina_fixa(app)

    return [("01_escritorio", ir("escritorio")), ("02_agente_selecionado", selecionar),
            ("03_ofertas", ir("ofertas")), ("04_relatorios", ir("relatorios")), ("05_agentes", ir("agentes")),
            ("06_configuracoes", ir("configuracoes")), ("07_chat_aberto", chat), ("08_ofertas_resultado", resultado),
            ("09_radar", _radar_com_pagina_salva), ("10_escritorio_natal", _natal(True)),
            ("11_escritorio_sem_natal", _natal(False))]


def _natal(ligado: bool) -> Callable[[object], None]:
    def preparar(app: object) -> None:
        app.ir_para("escritorio")  # type: ignore[attr-defined]
        if app.natal() != ligado:  # type: ignore[attr-defined]
            app.alternar_natal()  # type: ignore[attr-defined]
    return preparar


def _radar_com_pagina_salva(app: object) -> None:
    """Radar em pasta temporária, importando a página salva das fixtures (sem rede, sem tocar em dados/)."""
    import shutil
    import time
    from datetime import date

    from escritorio.orquestrador.radar_distribuicao import CaixaAgentes
    from escritorio.servicos.radar import ServicoRadar

    servicos = app.servicos  # type: ignore[attr-defined]
    antigo = servicos.radar
    pasta = Path(tempfile.mkdtemp(prefix="radar_captura_", dir=pasta_temporaria()))
    caixa = CaixaAgentes(pasta / "caixa_agentes.json")
    destinos = {d: (lambda payload, d=d: caixa.entregar(d, payload)) for d in
                ("Análise de Ofertas", "Revisor de Risco", "Social Media", "Diretor", "Mensageiro")}
    radar = ServicoRadar(servicos.executor, pasta_config=antigo.caminho_config.parent, pasta_dados=pasta,
                         reports_dir=pasta / "relatorios", destinos=destinos, hoje=lambda: date(2026, 12, 2),
                         abrir_link=lambda url: None)
    servicos.radar = radar
    radar.pasta_importar.mkdir(parents=True)
    shutil.copy(Path(__file__).parent / "fixtures" / "radar" / "lista_hotmart.html", radar.pasta_importar / "hotmart.html")
    radar.importar_paginas()
    fim = time.monotonic() + LIMITE_ANALISE_S
    while radar.estado.fase == "carregando" and time.monotonic() < fim:
        app.passo([], DT)  # type: ignore[attr-defined]
    app.ir_para("radar")  # type: ignore[attr-defined]
    app.telas["radar"].sel.selecionado = "Método Turbo"  # type: ignore[attr-defined]


def _analisar_pagina_fixa(app: object) -> None:
    """Roda o pipeline de verdade sobre a página fixa dos testes (fetcher falso, sem rede)."""
    import time

    import httpx

    from escritorio.ia.nsi_fetcher import FetcherSeguro
    from escritorio.orquestrador.nsi_pipeline import PipelineNSI
    from escritorio.testes.test_nsi_pipeline import HTML_OFERTA

    fetcher = FetcherSeguro(transporte=httpx.MockTransport(lambda r: httpx.Response(200, text=HTML_OFERTA)),
                            resolver=lambda host: ["93.184.216.34"])
    nsi = app.servicos.nsi  # type: ignore[attr-defined]
    nsi.fabrica_pipeline = lambda fila: PipelineNSI(fetcher=fetcher, fila=fila)
    app.ir_para("ofertas")  # type: ignore[attr-defined]
    nsi.iniciar("https://oferta-exemplo.test/curso", 3, "vi 40 anúncios ativos, no ar há 12 dias")
    fim = time.monotonic() + LIMITE_ANALISE_S
    while nsi.estado.fase == "carregando" and time.monotonic() < fim:
        app.passo([], DT)  # type: ignore[attr-defined]


def capturar_nova(prefixo: str = "") -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for largura, altura in RESOLUCOES:
        with tempfile.TemporaryDirectory(dir=pasta_temporaria()) as tmp:
            app = _montar_nova(Path(tmp), (largura, altura))
            try:
                for nome, preparar in _passos_nova():
                    preparar(app)
                    for _ in range(15):  # deixa a transição de tela (200 ms) terminar
                        app.passo([], DT)  # type: ignore[attr-defined]
                    caminho = app.capturar(OUT / f"{prefixo}{largura}x{altura}_{nome}.png")  # type: ignore[attr-defined]
                    print(f"  -> {caminho.name}")
            finally:
                app.encerrar()  # type: ignore[attr-defined]
    pygame.quit()
    print(f"capturas em {OUT}")
    return 0


def capturar_e2e(tamanho: tuple[int, int] = (1600, 900)) -> list[Path]:
    """Fluxo ponta a ponta pela interface (Radar → Ofertas → veredito → relatório → material; link manual).

    Dados, relatórios e config em pasta temporária: nada toca em dados/ nem na lista real de ofertas.
    """
    import dataclasses

    from escritorio.testes import apoio_e2e
    from escritorio.testes.apoio_ui import copiar_configs, montar_servicos
    from escritorio.ui.aplicacao import Aplicacao

    OUT.mkdir(parents=True, exist_ok=True)
    salvos: list[Path] = []
    with tempfile.TemporaryDirectory(dir=pasta_temporaria()) as tmp:
        pasta = Path(tmp)
        settings = dataclasses.replace(get_settings(), project_dir=pasta, data_dir=pasta / "dados",
                                       reports_dir=pasta / "relatorios", db_path=pasta / "dados" / "e2e.db",
                                       log_path=pasta / "dados" / "e2e.log")
        copiar_configs(pasta / "config")
        servicos = montar_servicos(pasta, settings)
        app = Aplicacao(servicos, caminho_prefs=pasta / "prefs.json", caminho_log=pasta / "app.log",
                        copiar=lambda texto: True, colar=lambda: "")
        app.abrir(tamanho)
        try:
            def salvar(nome: str) -> None:
                salvos.append(app.capturar(OUT / f"{nome}.png"))
                print(f"  -> {nome}.png")

            apoio_e2e.fluxo_radar(app, salvar)
            apoio_e2e.fluxo_manual(app, salvar)
        finally:
            app.encerrar()
    return salvos


ESCALA_CLOSEUP = 4
ANIMS_CLOSEUP = ("idle_baixo", "digitando", "falando", "alongando", "andar_baixo", "andar_cima", "andar_esq",
                 "andar_dir")


def capturar_sprites() -> Path:
    """Close-up de cada agente em todas as animações (escala 4x), para conferir rosto e acessórios."""
    from escritorio.ui import tema
    from escritorio.ui.sprites import gerador

    ids = list(gerador.VISUAIS)
    qw, qh = gerador.QW * ESCALA_CLOSEUP, gerador.QH * ESCALA_CLOSEUP
    margem, rotulo_w = 8, 120
    colunas = sum(gerador.ANIMACOES[a][1] for a in ANIMS_CLOSEUP)
    folha = pygame.Surface((rotulo_w + colunas * (qw + margem), len(ids) * (qh + margem) + margem))
    folha.fill((24, 28, 40))
    fonte = tema.fonte(tema.TAM_PEQ + 2, negrito=True)
    for i, aid in enumerate(ids):
        y = margem + i * (qh + margem)
        folha.blit(fonte.render(aid, True, (230, 232, 240)), (margem, y + qh // 2 - 8))
        x = rotulo_w
        origem = gerador.gerar_folha(aid)
        for anim in ANIMS_CLOSEUP:
            linha, n = gerador.ANIMACOES[anim]
            for quadro in range(n):
                recorte = origem.subsurface(pygame.Rect(quadro * gerador.QW, linha * gerador.QH,
                                                        gerador.QW, gerador.QH))
                folha.blit(pygame.transform.scale(recorte, (qw, qh)), (x, y))
                x += qw + margem
    OUT.mkdir(parents=True, exist_ok=True)
    caminho = OUT / "sprites_closeup.png"
    pygame.image.save(folha, str(caminho))
    print(f"  -> {caminho.name}")
    return caminho


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Capturas headless das telas")
    parser.add_argument("--classico", action="store_true", help="Captura a interface antiga (OfficeApp)")
    args = parser.parse_args(argv)
    if args.classico:
        return capturar_classico()
    pygame.init()
    capturar_sprites()
    return capturar_nova()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
