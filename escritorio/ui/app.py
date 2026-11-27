"""Janela desktop, eventos e integração entre pygame e o orquestrador."""

from __future__ import annotations

import argparse
import logging
import queue
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import pygame
import pygame_gui
from pygame_gui import UI_BUTTON_PRESSED
from pygame_gui.elements import UIButton, UITextEntryBox

from ..config.logging_config import configure_logging
from ..config.settings import Settings, get_settings
from ..dados.database import create_database
from ..dados.repository import Repository
from ..ia.comandos import e_comando_ia
from ..orquestrador.rh import interpretar_comando_rh
from ..orquestrador.squads import interpretar_comando_squad
from ..orquestrador.procedimentos import (
    calcular_margem,
    checar_promessas,
    conta_campanha,
    interpretar_procedimento,
    leitura_semanal,
    margem_da_oferta,
)
from ..ia.comandos import interpretar as interpretar_comando_ia
from ..orquestrador.agents import contar_agentes
from ..orquestrador.events import OfficeEvent
from ..orquestrador.orchestrator import OfficeOrchestrator
from . import tema
from .dashboard import (
    EstadoPainel,
    draw_chat_panel,
    draw_dashboard,
    draw_linha_tempo,
    draw_menu_ia,
    draw_pergunta_troca,
    draw_toast,
    draw_tooltip,
    draw_topbar,
    legenda_chat,
    rect_contador_topo,
)
from .barra import draw_ajuda, draw_barra_ferramentas, draw_resultado
from .painel_squads import draw_squads
from .scene import CARTAO, CENA_RECORTE_Y, OfficeScene, draw_agent_detail
from .vida import VidaEscritorio
from .theme import BASE_HEIGHT, BASE_WIDTH

# Deslocamento vertical entre as coordenadas da cena e as da janela base.
CENA_DY = tema.MAPA_Y - CENA_RECORTE_Y

# Tema do pygame_gui com os mesmos tokens do painel.
_HEX = {k: "#%02X%02X%02X" % v for k, v in tema.COR.items()}
def copiar_texto(texto: str) -> bool:
    """Área de transferência: SDL (pygame.scrap) e, no Windows, o comando clip como reserva."""
    try:
        if not pygame.scrap.get_init():
            pygame.scrap.init()
        pygame.scrap.put_text(texto)
        if pygame.scrap.get_text() == texto:  # confere: alguns drivers aceitam e não guardam
            return True
    except Exception:
        pass
    if sys.platform == "win32":
        try:
            # Os comandos copiados são ASCII; o clip do Windows lê no código de página do console.
            subprocess.run(["clip"], input=texto.encode("ascii", "replace"), check=True, timeout=5)
            return True
        except Exception:
            return False
    return False


COMO_CONFIGURAR_FONTES = (
    "Para buscar dados reais, rode no PowerShell e reabra o escritório: "
    "Meta Ads: setx META_ACCESS_TOKEN \"seu_token\" (token da Biblioteca de Anúncios). "
    "Hotmart: setx HOTMART_CLIENT_ID \"...\" e setx HOTMART_CLIENT_SECRET \"...\". "
    "Hoje essas fontes viram sinais de nicho; transformá-las em ofertas com preço e comissão ainda está pendente, "
    "por isso as ofertas continuam marcadas como SIMULADAS."
)

TEMA_GUI: dict[str, Any] = {
    "defaults": {
        "colours": {
            "normal_bg": _HEX["elevada"],
            "hovered_bg": _HEX["hover"],
            "disabled_bg": _HEX["superficie"],
            "selected_bg": _HEX["hover"],
            "active_bg": _HEX["borda"],
            "dark_bg": _HEX["fundo"],
            "normal_text": _HEX["texto"],
            "hovered_text": _HEX["texto"],
            "selected_text": _HEX["texto"],
            "disabled_text": _HEX["texto_2"],
            "active_text": _HEX["destaque"],
            "normal_border": _HEX["borda"],
            "hovered_border": _HEX["destaque"],
            "disabled_border": _HEX["borda"],
            "selected_border": _HEX["destaque"],
            "active_border": _HEX["destaque"],
            "text_cursor": _HEX["destaque"],
        },
        "misc": {"shape": "rounded_rectangle", "shape_corner_radius": "6", "border_width": "1",
                 "shadow_width": "0"},
    },
    "tool_tip": {
        "colours": {"dark_bg": _HEX["elevada"], "normal_text": _HEX["texto"], "normal_border": _HEX["destaque"]},
    },
}

# (chave, rótulo, tooltip, atalho)
ACOES: list[tuple[str, str, str]] = [
    ("coletar", "Coletar ofertas", "Busca ofertas nas fontes configuradas (ou simuladas, se não houver fonte)."),
    ("plano", "Plano do dia", "Gera o plano de tarefas e o briefing de hoje."),
    ("relatorio", "Relatório", "Grava o relatório diário em relatorios/."),
    ("fila", "Enviar fila", "Envia as mensagens aprovadas para Telegram/Discord."),
    ("enviar", "Novo alerta", "Escreve um alerta para enviar pelo mensageiro."),
    ("caixa", "Registrar caixa", "Registra um aporte no caixa: /deposito <valor>."),
]

logger = logging.getLogger(__name__)


class OfficeApp:
    """Aplicação desktop. O loop gráfico nunca espera por IA ou rede."""

    def __init__(self, settings: Settings, scale: float | None = None) -> None:
        self.settings = settings
        self.engine = create_database(settings.db_path)
        self.repository = Repository(self.engine)
        self.event_queue: queue.Queue[OfficeEvent] = queue.Queue()
        self.orchestrator = OfficeOrchestrator(self.repository, settings, self.event_queue)
        self.scale = self._clamp_scale(scale or settings.default_scale)
        self.window: pygame.Surface | None = None
        self.manager: pygame_gui.UIManager | None = None
        self.chat_entry: UITextEntryBox | None = None
        self.send_button: UIButton | None = None
        self.pause_button: UIButton | None = None
        self.close_button: UIButton | None = None
        self.history_button: UIButton | None = None
        self.vida = VidaEscritorio()
        self.mostrar_historico = False
        self._texto_pausa = ""
        self.action_buttons: dict[str, UIButton] = {}
        self.base_surface = pygame.Surface((BASE_WIDTH, BASE_HEIGHT))
        self.scene = OfficeScene()
        self.scene_surface = pygame.Surface((self.scene.width, self.scene.height))
        self.estado_painel = EstadoPainel()
        self.quadro = tema.Quadro()
        self._offset = (0, 0)  # margem quando a janela tem proporção diferente de 16:10
        self.hitboxes: list[tuple[str, pygame.Rect]] = []
        self.snapshot: dict[str, Any] = {
            "agents": [],
            "counters": {},
            "cash": {},
            "health": {},
            "state": "IA DESLIGADA",
            "monthly_goal": self.settings.monthly_goal,
            "pipeline": {},
            "messenger": {},
            "plan": None,
        }
        self.messages = self._load_messages()
        self.selected_id: str | None = None
        self.pending_chat = False
        self._pendente_desde: float | None = None   # quando a IA começou a pensar (animação)
        self.ajuda_aberta = False
        self.squads_aberto = False
        self.squad_sel: str | None = None
        self.resultado: tuple[str, str] | None = None   # (título, texto) do último procedimento
        self.acoes_desabilitadas: dict[str, str] = {}
        self.running = False
        self.last_log_refresh = 0.0
        self.agent_logs: list[dict[str, str]] = []
        self._last_snapshot_request = 0.0
        self._esc_press_time: float | None = None
        self.toast_message: str = ""
        self.toast_tone: str = "info"
        self.toast_until: float = 0.0
        self.pergunta_troca: dict[str, Any] | None = None  # modo manual: "Trocar? [Trocar] [Manter]"

    def _clamp_scale(self, value: float) -> float:
        return max(self.settings.min_scale, min(self.settings.max_scale, value))

    def _load_messages(self) -> list[dict[str, str]]:
        return [
            {"role": item.role, "content": item.content}
            for item in self.repository.recent_chat_messages(limit=20)
        ]

    def _add_assistant_message(self, text: str, *, local: bool) -> None:
        """Adiciona resposta no chat. O mesmo texto em menos de 60 s não repete:
        a mensagem anterior sai e a nova entra no fim com contador "(×N)"."""
        base = re.sub(r" \(×\d+\)$", "", text)
        agora = time.monotonic()
        for indice in range(len(self.messages) - 1, -1, -1):
            item = self.messages[indice]
            if item.get("role") != "assistant" or item.get("base") != base:
                continue
            if agora - float(item.get("at", 0.0)) < 60:
                contador = int(item.get("count", 1)) + 1
                del self.messages[indice]
                self.messages.append({
                    "role": "assistant", "content": f"{base} (×{contador})", "local": local,
                    "base": base, "at": agora, "count": contador,
                })
                return
            break
        self.messages.append(
            {"role": "assistant", "content": text, "local": local, "base": base, "at": agora, "count": 1}
        )

    def _create_window(self) -> None:
        width = max(640, int(BASE_WIDTH * self.scale))
        height = max(400, int(BASE_HEIGHT * self.scale))
        self.window = pygame.display.set_mode((width, height), pygame.RESIZABLE)
        pygame.display.set_caption("Escritório de Ofertas")
        self._offset = (0, 0)
        self._create_manager(width, height)

    def _ajustar_a_janela(self, width: int, height: int) -> None:
        """Janela redimensionada: escala o canvas 1280×800 para caber, sem distorcer."""
        chat_text = self.chat_entry.get_text() if self.chat_entry is not None else ""
        self.scale = max(0.5, min(width / BASE_WIDTH, height / BASE_HEIGHT))
        self.window = pygame.display.set_mode((width, height), pygame.RESIZABLE)
        self._offset = (
            (width - int(BASE_WIDTH * self.scale)) // 2,
            (height - int(BASE_HEIGHT * self.scale)) // 2,
        )
        self._create_manager(width, height)
        if self.chat_entry is not None and chat_text:
            self.chat_entry.set_text(chat_text)

    def _create_manager(self, width: int, height: int) -> None:
        self.manager = pygame_gui.UIManager((width, height), TEMA_GUI)
        ox, oy = self._offset

        def scaled_rect(x: int, y: int, w: int, h: int) -> pygame.Rect:
            return pygame.Rect(
                ox + int(x * self.scale), oy + int(y * self.scale), int(w * self.scale), int(h * self.scale)
            )

        # Barra de ferramentas: desenhada por nós (barra.py), com ícones; clique via Quadro.
        self.action_buttons = {}

        entrada_w = tema.MAPA_W - 2 * tema.PAD - 100 - 8
        self.chat_entry = UITextEntryBox(
            relative_rect=scaled_rect(tema.PAD, tema.CHAT_Y + 92, entrada_w, 40),
            manager=self.manager,
            placeholder_text="Peça algo ao Diretor (Enter envia)",
        )
        self.send_button = UIButton(
            relative_rect=scaled_rect(tema.PAD + entrada_w + 8, tema.CHAT_Y + 92, 100, 40),
            text="Enviar",
            manager=self.manager,
        )
        self._sincronizar_acoes()
        # Botões do cartão do agente (rodapé do cartão).
        y_botoes = CARTAO.bottom - 48
        x_botoes = CARTAO.x + tema.PAD
        self.pause_button = UIButton(
            relative_rect=scaled_rect(x_botoes, y_botoes, 120, 32), text="Pausar", manager=self.manager
        )
        self.history_button = UIButton(
            relative_rect=scaled_rect(x_botoes + 128, y_botoes, 132, 32), text="Ver histórico", manager=self.manager
        )
        self.close_button = UIButton(
            relative_rect=scaled_rect(CARTAO.right - tema.PAD - 90, y_botoes, 90, 32), text="Fechar",
            manager=self.manager,
        )
        self._texto_pausa = ""
        self._set_overlay_buttons_visible(self.selected_id is not None)

    def _set_overlay_buttons_visible(self, visible: bool) -> None:
        for button in (self.pause_button, self.close_button, self.history_button):
            if button is None:
                continue
            try:
                if visible:
                    button.show()
                else:
                    button.hide()
            except AttributeError:
                button.relative_rect = pygame.Rect(-500, -500, 1, 1)

    def _rebuild_scale(self, new_scale: float) -> None:
        """Reconstrói a UI preservando o texto do chat."""
        chat_text = ""
        if self.chat_entry is not None:
            chat_text = self.chat_entry.get_text()

        self.scale = self._clamp_scale(new_scale)
        width = max(640, int(BASE_WIDTH * self.scale))
        height = max(400, int(BASE_HEIGHT * self.scale))
        self.window = pygame.display.set_mode((width, height), pygame.RESIZABLE)
        self._offset = (0, 0)
        self._create_manager(width, height)

        if self.chat_entry is not None and chat_text:
            self.chat_entry.set_text(chat_text)

    def _submit_text(self, text: str) -> None:
        """Envia texto para o chat ou processa comandos especiais."""
        if not text:
            return
        if e_comando_ia(text):
            self.messages.append({"role": "user", "content": text})
            resultado = interpretar_comando_ia(text)
            if isinstance(resultado, str):
                self.messages.append({"role": "assistant", "content": resultado, "local": True})
            else:
                self.orchestrator.ia(*resultado)
            return
        procedimento = interpretar_procedimento(text)
        if procedimento is not None:
            self.messages.append({"role": "user", "content": text})
            if isinstance(procedimento, str):
                self.messages.append({"role": "assistant", "content": procedimento, "local": True})
            else:
                self._rodar_procedimento(*procedimento)
            return
        comando_squad = interpretar_comando_squad(text)
        if comando_squad is not None:
            self.messages.append({"role": "user", "content": text})
            if isinstance(comando_squad, str):
                self.messages.append({"role": "assistant", "content": comando_squad, "local": True})
            else:
                self.orchestrator.squad(*comando_squad)
                if comando_squad[0] == "squad_criar":
                    self.squads_aberto, self.squad_sel = True, None  # mostra o desenho do Arquiteto
            return
        comando_rh = interpretar_comando_rh(text)
        if comando_rh is not None:
            self.messages.append({"role": "user", "content": text})
            if isinstance(comando_rh, str):
                self.messages.append({"role": "assistant", "content": comando_rh, "local": True})
            else:
                self.orchestrator.rh(*comando_rh)
            return
        # Intercepta /importar antes de ir para o chat do Diretor
        if text.startswith("/importar"):
            path = text[len("/importar"):].strip()
            self.messages.append({"role": "user", "content": text})
            self.pending_chat = True
            self.orchestrator.import_metrics(path)
            return
        if text.startswith("/relatorio"):
            self.messages.append({"role": "user", "content": text})
            self.pending_chat = True
            self.orchestrator.generate_report()
            return
        if text.startswith("/plano"):
            self.messages.append({"role": "user", "content": text})
            self.pending_chat = True
            self.orchestrator.request_plan()
            return
        if text.startswith("/coletar"):
            self.messages.append({"role": "user", "content": text})
            self.pending_chat = True
            remainder = text[len("/coletar"):].strip()
            try:
                count = int(remainder.split()[0]) if remainder else 8
            except (IndexError, ValueError):
                count = 8
            self.orchestrator.collect_offers(count)
            return
        if text.startswith("/teste"):
            # /teste <id_da_oferta>
            self.messages.append({"role": "user", "content": text})
            self.pending_chat = True
            offer_id = text[len("/teste"):].strip()
            if offer_id:
                self.orchestrator.start_test(offer_id)
            else:
                self.messages.append({
                    "role": "assistant",
                    "content": "Uso: /teste <id_da_oferta>",
                    "local": True,
                })
            return
        if text.startswith("/gasto"):
            # /gasto <teste_id> <valor> [motivo]
            self.messages.append({"role": "user", "content": text})
            self.pending_chat = True
            parts = text.split(maxsplit=3)
            if len(parts) >= 3:
                payload = "|".join(parts[1:])
                self.orchestrator.register_test_spend(payload)
            return
        if text.startswith("/decisao"):
            # /decisao <teste_id> <dia> <decisao>
            self.messages.append({"role": "user", "content": text})
            self.pending_chat = True
            parts = text.split(maxsplit=3)
            if len(parts) >= 4:
                payload = "|".join(parts[1:4])
                self.orchestrator.decide_test(payload)
            return
        if text.startswith("/deposito"):
            # /deposito <valor> [motivo] — aporte do dono (não é lucro)
            self.messages.append({"role": "user", "content": text})
            self.pending_chat = True
            parts = text.split(maxsplit=2)
            if len(parts) >= 2:
                payload = "|".join(parts[1:])
                self.orchestrator.deposit_cash(payload)
            else:
                self.messages.append({
                    "role": "assistant",
                    "content": "Uso: /deposito <valor> [motivo]",
                    "local": True,
                })
            return
        if text.startswith("/receita"):
            # /receita <valor> [motivo] [receber] — receita confirmada.
            # O motivo pode ter várias palavras; "receber" só é flag na última.
            self.messages.append({"role": "user", "content": text})
            self.pending_chat = True
            remainder = text[len("/receita"):].strip()
            if not remainder:
                self.messages.append({
                    "role": "assistant",
                    "content": "Uso: /receita <valor> [motivo] [receber]",
                    "local": True,
                })
                return
            valor, _, resto = remainder.partition(" ")
            motivo = resto.strip()
            flag = ""
            if motivo.lower().endswith(" receber"):
                motivo = motivo[: -len(" receber")].strip()
                flag = "receber"
            elif motivo.lower() in {"receber", "a_receber"}:
                motivo = "receita confirmada"
                flag = "receber"
            if not motivo:
                motivo = "receita confirmada"
            payload = "|".join([valor.strip(), motivo, flag]).rstrip("|")
            self.orchestrator.register_credit(payload)
            return
        if text.startswith("/alertar"):
            # /alertar [canal] <mensagem>
            self.messages.append({"role": "user", "content": text})
            self.pending_chat = True
            remainder = text[len("/alertar"):].strip()
            channel = "LOCAL"
            if remainder.split(maxsplit=1) and remainder.split(maxsplit=1)[0].upper() in {
                "LOCAL",
                "TELEGRAM",
                "DISCORD",
            }:
                parts = remainder.split(maxsplit=1)
                channel = parts[0].upper()
                remainder = parts[1] if len(parts) > 1 else ""
            self.orchestrator.queue_message(remainder, channel=channel)
            return
        if text.startswith("/enviar"):
            self.messages.append({"role": "user", "content": text})
            self.pending_chat = True
            self.orchestrator.flush_messages()
            return
        self.messages.append({"role": "user", "content": text})
        self.pending_chat = True
        self.orchestrator.submit_chat(text)

    def _send_chat(self) -> None:
        if self.chat_entry is None:
            return
        text = self.chat_entry.get_text().strip()
        if not text:
            return
        self.chat_entry.set_text("")
        self._submit_text(text)

    def _melhor_oferta(self) -> dict[str, Any] | None:
        ofertas = list((self.snapshot.get("pipeline") or {}).get("offers") or [])
        return max(ofertas, key=lambda o: o.get("score") or 0) if ofertas else None

    def _rodar_procedimento(self, nome: str, dados: Any) -> None:
        """Procedimentos por regra (goose-skills): rodam na hora, sem IA e sem rede."""
        oferta = self._melhor_oferta()
        if nome == "checar":
            c = checar_promessas(str(dados))
            titulo, corpo = "Checagem de promessas e política de anúncio", c.texto(limite=14)
            resumo = f"Checagem: {c.veredito} ({len(c.alertas)} alerta(s)). Detalhes na tela."
        elif nome == "margem":
            v = dict(dados or {})
            if not ({"preco", "custo", "comissao"} & v.keys()) and oferta:
                m = calcular_margem(preco=oferta.get("price"), comissao=oferta.get("commission"), cpa=v.get("cpa"))
                origem = str(oferta.get("name", "")).replace("[SIMULADO]", "").strip()
                titulo = f"Margem da melhor oferta: {origem}" + (" (SIMULADA)" if "[SIMULADO]" in str(oferta.get("name")) else "")
            else:
                m = calcular_margem(preco=v.get("preco"), custo=v.get("custo"), frete=v.get("frete", 0.0),
                                    taxa_plataforma=v.get("taxa", 0.0), taxa_pagamento=v.get("pagamento", 0.0),
                                    imposto=v.get("imposto", 0.0), cpa=v.get("cpa"), comissao=v.get("comissao"))
                titulo = "Calculadora de margem"
            corpo = m.texto()
            resumo = m.linhas[-1]
        elif nome == "campanha":
            v = dict(dados or {})
            margem = margem_da_oferta(oferta)
            lucro = v.get("lucro") or (margem.lucro_antes_anuncio if margem else None)
            conta = conta_campanha(orcamento=v.get("orcamento", 150.0), cpa=v.get("cpa"), meta_vendas=v.get("meta"),
                                   lucro_por_venda=lucro,
                                   origem_lucro="você informou" if v.get("lucro") else "comissão da melhor oferta")
            titulo, corpo = "A meta cabe no orçamento?", conta.texto()
            resumo = next((linha for linha in conta.linhas if linha.startswith("esperado")), conta.linhas[-1])
        elif nome == "semanal":
            metricas = self.repository.get_ad_metrics_for_analysis(days=8)
            leitura = leitura_semanal(metricas)
            titulo, corpo = "Leitura da semana", leitura["texto"]
            resumo = corpo.splitlines()[0]
            try:
                pasta = self.settings.reports_dir
                pasta.mkdir(parents=True, exist_ok=True)
                arquivo = pasta / f"semanal_{datetime.now():%Y-%m-%d}.md"
                arquivo.write_text(f"# Leitura da semana\n\n{corpo}\n", encoding="utf-8")
                resumo += f" · salvo em {arquivo.name}"
            except OSError:
                logger.exception("Não consegui salvar a leitura semanal")
        else:
            return
        self.resultado = (titulo, corpo)
        self.messages.append({"role": "assistant", "content": resumo, "local": True})

    def _handle_ui_event(self, event: pygame.event.Event) -> None:
        if event.type == UI_BUTTON_PRESSED:
            if event.ui_element is self.send_button:
                self._send_chat()
            elif event.ui_element is self.pause_button and self.selected_id:
                self.orchestrator.toggle_agent(self.selected_id)
            elif event.ui_element is self.history_button and self.selected_id:
                self.mostrar_historico = not self.mostrar_historico
                self.history_button.set_text("Ver resumo" if self.mostrar_historico else "Ver histórico")
            elif event.ui_element is self.close_button:
                self.selected_id = None
                self.mostrar_historico = False
                self._set_overlay_buttons_visible(False)
            else:
                for key, button in self.action_buttons.items():
                    if event.ui_element is button:
                        self._run_action(key)
                        break

    # ------------------------------------------------------------- ações

    def _sincronizar_acoes(self) -> None:
        """Desabilita ações que não fazem sentido agora (motivo aparece no tooltip)."""
        conectado = bool((self.snapshot.get("messenger") or {}).get("connected"))
        self.acoes_desabilitadas = {} if conectado else {
            "fila": "Conecte o Telegram ou o Discord na aba Mensageiro para enviar a fila.",
        }
        self._mensageiro_conectado = conectado

    def _clique_no_painel(self, pos: tuple[int, int]) -> bool:
        """Trata cliques em abas, chips, ofertas e filtros. True se consumiu o clique."""
        alvo = self.quadro.clique_em(pos)
        estado = self.estado_painel
        if getattr(self, "ajuda_aberta", False):
            if alvo is None or alvo.acao != "nada":
                self.ajuda_aberta = False  # clique fora (ou em Fechar) fecha a ajuda
            return True
        if getattr(self, "resultado", None) is not None:
            if alvo is None or alvo.acao != "nada":
                self.resultado = None  # clique fora (ou em Fechar) fecha o relatório
            return True
        if getattr(self, "squads_aberto", False):
            if alvo is None or alvo.acao == "squads_fechar" or (alvo.acao == "barra" and alvo.dado == "squads"):
                self.squads_aberto = False
                return True
            if alvo.acao == "squad_sel":
                self.squad_sel = str(alvo.dado)
                return True
            if alvo.acao == "squad":
                comando, sid = alvo.dado
                self.squad_sel = sid
                self.orchestrator.squad(comando, sid)
                return True
            if alvo.acao == "preencher":
                self.squads_aberto = False  # fecha para você escrever no chat
            elif alvo.acao != "barra":
                return True
        if alvo is not None and alvo.acao == "barra":
            if alvo.dado == "squads":
                self.squads_aberto = True
                return True
            if alvo.dado == "ajuda":
                self.ajuda_aberta = True
            elif alvo.dado not in getattr(self, "acoes_desabilitadas", {}):
                self._run_action(str(alvo.dado))
            return True
        if estado.menu_ia and (alvo is None or alvo.acao not in ("ia", "aba", "menu_ia", "nada")):
            estado.menu_ia = False  # clique fora fecha o menu e não aciona o que estava atrás
            return True
        if estado.linha_tempo and (alvo is None or alvo.acao not in ("contador", "fontes", "nada")):
            estado.linha_tempo = False
            return True
        if alvo is None:
            return False
        if alvo.acao == "contador":
            estado.linha_tempo = not estado.linha_tempo
            estado.menu_ia = False
        elif alvo.acao == "fontes":
            estado.linha_tempo = False
            self.messages.append({"role": "assistant", "content": COMO_CONFIGURAR_FONTES, "local": True})
            self._toast("Passo a passo das fontes enviado no chat.", "info")
        elif alvo.acao == "msg_secao":
            estado.msg_secao = str(alvo.dado)
        elif alvo.acao == "msg":
            comando, payload = alvo.dado
            self.orchestrator.mensageiro(comando, payload)
        elif alvo.acao == "enviar_fila":
            self.orchestrator.flush_messages()
            self._toast("Enviando a fila…", "info")
        elif alvo.acao == "copiar":
            if copiar_texto(str(alvo.dado)):
                self._toast("Comando copiado. Cole no PowerShell, troque o texto em maiúsculas e reinicie o "
                            "escritório.", "ok", seconds=8.0)
            else:
                self._toast(f"Não consegui copiar. Digite no PowerShell: {alvo.dado}", "warn", seconds=10.0)
        elif alvo.acao == "menu_ia":
            estado.menu_ia = not estado.menu_ia
            estado.linha_tempo = False
        elif alvo.acao == "ia":
            comando, payload = alvo.dado
            self.orchestrator.ia(comando, payload)
            estado.menu_ia = False
        elif alvo.acao == "preencher":
            if self.chat_entry is not None:
                self.chat_entry.set_text(str(alvo.dado))
                self.chat_entry.focus()
            self._toast("Complete o valor no chat e aperte Enter.", "info")
        elif alvo.acao == "troca_resp":
            if self.pergunta_troca is not None:
                self.orchestrator.ia("ia_responder_troca", {
                    "trocar": bool(alvo.dado),
                    "para": self.pergunta_troca.get("para"),
                    "texto": self.pergunta_troca.get("texto"),
                })
            self.pergunta_troca = None
        elif alvo.acao == "aba":
            estado.aba = str(alvo.dado)
            estado.oferta_id = None
            estado.menu_ia = False
        elif alvo.acao == "oferta":
            estado.oferta_id = alvo.dado
        elif alvo.acao == "simuladas":
            estado.mostrar_simuladas = bool(alvo.dado)
            estado.scroll_ofertas = 0
        return True

    def _toast(self, message: str, tone: str = "info", seconds: float = 6.0) -> None:
        """Mostra um aviso curto no rodapé do escritório."""

        self.toast_message = message
        self.toast_tone = tone
        self.toast_until = time.monotonic() + seconds

    def _run_action(self, key: str) -> None:
        """Executa uma ação rápida do painel de controle."""

        if key == "coletar":
            self.orchestrator.collect_offers(8)
            self._toast("Coleta de ofertas iniciada (modo simulação).", "info")
        elif key == "plano":
            self.orchestrator.request_plan()
            self._toast("Plano do dia solicitado.", "info")
        elif key == "relatorio":
            self.orchestrator.generate_report()
            self._toast("Relatório diário solicitado.", "info")
        elif key == "fila":
            self.orchestrator.flush_messages()
            self._toast("Fila de mensagens processada.", "info")
        elif key == "enviar":
            self._submit_text("/alertar ")
        elif key == "caixa":
            # Foca o chat para o dono escrever o valor do aporte.
            self._toast("Digite no chat: /deposito <valor> [motivo]", "info")
            if self.chat_entry is not None:
                self.chat_entry.focus()
                self.chat_entry.set_text("/deposito ")

    def _handle_pygame_event(self, event: pygame.event.Event) -> None:
        if event.type == pygame.QUIT:
            self.running = False
            return

        if event.type == pygame.VIDEORESIZE:
            self._ajustar_a_janela(max(640, event.w), max(400, event.h))
            return

        if event.type == pygame.MOUSEWHEEL:
            pos = self._mouse_base()
            if pos and pos[0] >= tema.PAINEL_X and self.estado_painel.aba == "ofertas":
                self.estado_painel.scroll_ofertas = max(0, self.estado_painel.scroll_ofertas - event.y)
            return

        if event.type == pygame.KEYDOWN:
            chat_focused = self.chat_entry is not None and self.chat_entry.is_focused

            if event.key == pygame.K_F1:
                self.ajuda_aberta = not self.ajuda_aberta
                return
            if event.key == pygame.K_ESCAPE and self.ajuda_aberta:
                self.ajuda_aberta = False
                return
            if event.key == pygame.K_ESCAPE and self.resultado is not None:
                self.resultado = None
                return
            if event.key == pygame.K_ESCAPE and self.squads_aberto:
                self.squads_aberto = False
                return
            if event.key == pygame.K_ESCAPE and (self.estado_painel.menu_ia or self.pergunta_troca
                                                 or self.estado_painel.linha_tempo):
                self.estado_painel.menu_ia = False
                self.estado_painel.linha_tempo = False
                self.pergunta_troca = None
                return
            if event.key == pygame.K_ESCAPE:
                now = time.monotonic()
                if chat_focused:
                    # ESC com chat focado: apenas tira foco
                    self.chat_entry.unfocus()
                    self._esc_press_time = None
                else:
                    # ESC sem foco: double-tap em 1.5s para sair
                    if self._esc_press_time and (now - self._esc_press_time) <= 1.5:
                        self.running = False
                    else:
                        self._esc_press_time = now
                return

            if event.key == pygame.K_RETURN:
                # Enter sempre envia (mesmo sem foco, por compatibilidade)
                self._send_chat()
                return

            if event.key == pygame.K_i and pygame.key.get_mods() & pygame.KMOD_CTRL:
                self.estado_painel.aba = "ia"
                self.estado_painel.oferta_id = None
                self.estado_painel.menu_ia = False
                return

            # Atalhos de zoom: só com Ctrl
            if event.key in (pygame.K_PLUS, pygame.K_EQUALS):
                if pygame.key.get_mods() & pygame.KMOD_CTRL:
                    self._rebuild_scale(self.scale + 0.1)
                return
            if event.key == pygame.K_MINUS:
                if pygame.key.get_mods() & pygame.KMOD_CTRL:
                    self._rebuild_scale(self.scale - 0.1)
                return

        # Drag & drop de arquivo (CSV/XLSX)
        if event.type == pygame.DROPFILE:
            self._handle_drop_file(event.file)

        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            base_mouse = self._para_base(event.pos)
            if self._clique_no_painel(base_mouse):
                return
            if self.selected_id is not None and CARTAO.collidepoint(base_mouse):
                return  # clique dentro do cartão aberto não seleciona quem está atrás
            for agent_id, rect in reversed(self.hitboxes):
                if rect.collidepoint(base_mouse):
                    self.selected_id = agent_id
                    self.mostrar_historico = False
                    if self.history_button is not None:
                        self.history_button.set_text("Ver histórico")
                    self._set_overlay_buttons_visible(True)
                    self.last_log_refresh = 0.0
                    break

    def _handle_drop_file(self, filepath: str) -> None:
        """Processa arquivo arrastado para a janela."""
        from pathlib import Path
        path = Path(filepath)
        if path.suffix.lower() in (".csv", ".xlsx", ".xls"):
            self._submit_text(f"/importar {filepath}")
        else:
            self.messages.append({
                "role": "assistant",
                "content": f"Formato não suportado: {path.suffix}. Use .csv ou .xlsx"
            })

    def _consume_events(self) -> None:
        while True:
            try:
                event = self.event_queue.get_nowait()
            except queue.Empty:
                break
            if event.type == "snapshot":
                self.snapshot = event.data
            elif event.type == "agent_update":
                self._update_agent(event.data)
            elif event.type == "health":
                self.snapshot["health"] = event.data
                self.snapshot["state"] = (
                    "OPERATIVO"
                    if event.data.get("online") and event.data.get("selected_model")
                    else "IA DESLIGADA"
                )
            elif event.type == "chat_pending":
                self.pending_chat = True
            elif event.type == "chat_reply":
                self.pending_chat = False
                self._add_assistant_message(event.data.get("text", ""), local=False)
            elif event.type == "chat_error":
                self.pending_chat = False
                self._add_assistant_message(f"Erro local: {event.data.get('text', '')}", local=True)
            elif event.type == "pipeline_report":
                self._handle_pipeline_report(event.data)
            elif event.type == "test_update":
                self._handle_test_update(event.data)
            elif event.type == "report_ready":
                self._toast(event.data.get("message", "Relatório gerado."), "ok")
                self.messages.append({
                    "role": "assistant",
                    "content": event.data.get("message", "Relatório diário gravado."),
                    "local": True,
                })
            elif event.type == "oferta_pronta":
                nome = str(event.data.get("nome", "")).replace("[SIMULADO]", "").strip()
                inicio = "Primeira oferta pronta" if event.data.get("primeira") else "Nova oferta pronta"
                simulada = event.data.get("simulada", True)
                fonte = event.data.get("fonte", "")
                if simulada:
                    sufixo = " · simulada"
                else:
                    sufixo = f" · real · {fonte}"
                self._toast(f"{inicio}: {nome} · score {event.data.get('score', '—')}{sufixo}", "ok", seconds=8.0)
            elif event.type == "ia_troca":
                self._toast(str(event.data.get("texto", "IA trocada.")), "warn", seconds=8.0)
            elif event.type in ("ia_aviso", "aviso"):
                self._toast(str(event.data.get("texto", "")), str(event.data.get("tom", "info")))
            elif event.type == "ia_pergunta_troca":
                self.pergunta_troca = dict(event.data)
            elif event.type == "conversa":
                falas = [(f.get("quem", ""), f.get("texto", "")) for f in event.data.get("falas", [])]
                tom = str(event.data.get("tom", "normal"))
                a, b = event.data.get("a", ""), event.data.get("b", "")
                foi = self.vida.iniciar_conversa(a, b, falas, resumo=event.data.get("resumo", ""), tom=tom)
                if not foi and tom != "normal":
                    # Discussão e briga não esperam ninguém ficar livre: acontecem onde eles estão.
                    self.vida.falar_no_lugar(a, b, falas, resumo=event.data.get("resumo", ""), tom=tom)
            elif event.type == "rh":
                texto = str(event.data.get("texto", ""))
                self.vida.feed.append(texto)
                if event.data.get("tipo") != "discussao":  # discussão comum só vai para a atividade
                    self._toast(texto, str(event.data.get("tom", "info")), seconds=7.0)
            elif event.type == "entrega":
                self.vida.entrega(event.data.get("de", ""), event.data.get("para", ""), event.data.get("texto", ""))
            elif event.type == "plan_ready":
                self.snapshot["plan"] = event.data
                self._toast(event.data.get("message", "Plano pronto."), "ok")
                self.messages.append({
                    "role": "assistant",
                    "content": event.data.get("message", "Plano do dia pronto."),
                    "local": True,
                })
            elif event.type == "message_queued":
                self._toast(event.data.get("message", "Mensagem enfileirada."), "info")
                self.messages.append({
                    "role": "assistant",
                    "content": event.data.get("message", "Mensagem enfileirada."),
                    "local": True,
                })
            elif event.type == "message_flush":
                self._toast(event.data.get("message", "Fila processada."), "ok")
                self.messages.append({
                    "role": "assistant",
                    "content": event.data.get("message", "Fila processada."),
                    "local": True,
                })
            elif event.type == "cash_update":
                self._handle_cash_update(event.data)

    def _handle_pipeline_report(self, data: dict[str, Any]) -> None:
        """Atualiza o painel após uma rodada de coleta de ofertas."""

        total = int(data.get("total", 0))
        validated = int(data.get("validated", 0))
        rejected = int(data.get("rejected", 0))
        best = data.get("best_offer_id")
        score = int(data.get("best_score", 0))
        message = (
            f"Coleta concluída: {total} oferta(s), {validated} validada(s), "
            f"{rejected} rejeitada(s)."
        )
        if best:
            message += f" Melhor: {str(best)[:12]} (score {score}). Use /teste {best} para abrir."
        self._toast(message, "ok" if validated else "warn")
        self.messages.append({"role": "assistant", "content": message, "local": True})

    def _handle_cash_update(self, data: dict[str, Any]) -> None:
        """Atualiza caixa/meta do painel após aporte ou receita."""

        self.snapshot["cash"] = {
            "pocket": data.get("pocket", 0),
            "receivable": data.get("receivable", 0),
            "available": data.get("available", 0),
        }
        counters = self.snapshot.setdefault("counters", {})
        counters["month_profit"] = data.get("month_profit", 0)
        message = data.get("message", "Caixa atualizado.")
        self._toast(message, "ok")
        self.messages.append({"role": "assistant", "content": message, "local": True})

    def _handle_test_update(self, data: dict[str, Any]) -> None:
        """Atualiza o progresso do teste exibido no painel."""

        pipeline = self.snapshot.setdefault("pipeline", {})
        pipeline["test"] = {
            "test_id": data.get("test_id"),
            "offer_id": data.get("offer_id"),
            "day": data.get("day", 1),
            "total_days": data.get("total_days", 7),
            "spent": data.get("spent", 0),
            "pocket_cap": data.get("pocket_cap", 150),
            "status": data.get("status", ""),
            "decision_day_2": data.get("decision_day_2"),
            "decision_day_4": data.get("decision_day_4"),
            "decision_day_7": data.get("decision_day_7"),
        }
        self.snapshot["test"] = pipeline["test"]
        message = data.get("message", "Teste atualizado.")
        self._toast(message, "ok")
        self.messages.append({"role": "assistant", "content": message, "local": True})

    def _update_agent(self, update: dict[str, Any]) -> None:
        agent_id = update.get("agent_id")
        for agent in self.snapshot.get("agents", []):
            if agent.get("id") == agent_id:
                agent.update(update)
                break
        else:
            agent = {"id": agent_id, "name": agent_id, "role": "Agente"}
            agent.update(update)
            self.snapshot.setdefault("agents", []).append(agent)

    def _selected_agent(self) -> dict[str, Any] | None:
        if self.selected_id is None:
            return None
        return next(
            (agent for agent in self.snapshot.get("agents", []) if agent.get("id") == self.selected_id),
            None,
        )

    def _refresh_logs(self) -> None:
        if self.selected_id is None:
            self.agent_logs = []
            return
        now = time.monotonic()
        if now - self.last_log_refresh < 0.7:
            return
        self.last_log_refresh = now
        self.agent_logs = self.repository.recent_agent_logs(self.selected_id, limit=20)

    def _draw(self, mouse_pos: tuple[int, int] | None) -> None:
        self.quadro = tema.Quadro()
        q = self.quadro
        self.base_surface.fill(tema.COR["fundo"])
        # Contagem a partir da lista ATUAL de agentes (os eventos chegam entre snapshots).
        agentes = self.snapshot.get("agents") or []
        if agentes:
            self.snapshot.setdefault("counters", {}).update(contar_agentes(agentes))

        # Cena: desenhada no seu próprio canvas e recortada para a área do mapa.
        mouse_cena = None if mouse_pos is None else (mouse_pos[0], mouse_pos[1] - CENA_DY)
        self.vida.sincronizar(self.snapshot.get("agents") or [])
        self.snapshot["feed"] = list(self.vida.feed)
        hitboxes = self.scene.draw(
            self.scene_surface, self.snapshot, selected_id=self.selected_id, mouse_pos=mouse_cena,
            vida=self.vida,
        )
        recorte = pygame.Rect(0, CENA_RECORTE_Y, tema.MAPA_W, tema.MAPA_H)
        self.base_surface.blit(self.scene_surface, (0, tema.MAPA_Y), recorte)
        self.hitboxes = [(agent_id, rect.move(0, CENA_DY)) for agent_id, rect in hitboxes]

        if self.pending_chat and self._pendente_desde is None:
            self._pendente_desde = time.monotonic()
        elif not self.pending_chat:
            self._pendente_desde = None
        pensando = None if self._pendente_desde is None else time.monotonic() - self._pendente_desde
        draw_topbar(self.base_surface, self.snapshot, q, pensando_s=pensando)
        draw_dashboard(self.base_surface, self.snapshot, q, self.estado_painel)
        draw_barra_ferramentas(self.base_surface, q, desabilitados=self.acoes_desabilitadas, mouse=mouse_pos)
        draw_chat_panel(self.base_surface, self.messages, pending=self.pending_chat, q=q,
                        legenda=legenda_chat(self.snapshot), pensando_s=pensando)
        self._refresh_logs()
        agente = self._selected_agent()
        draw_agent_detail(self.base_surface, agente, self.agent_logs, snapshot=self.snapshot,
                          historico=self.mostrar_historico)
        if agente is not None and self.pause_button is not None:
            texto_pausa = "Retomar" if agente.get("paused") else "Pausar"
            if texto_pausa != self._texto_pausa:
                self.pause_button.set_text(texto_pausa)
                self._texto_pausa = texto_pausa
        if self.estado_painel.linha_tempo:
            draw_linha_tempo(self.base_surface, self.snapshot.get("contador"), rect_contador_topo(self.snapshot),
                             q, agora=time.time())
        if self.estado_painel.menu_ia:
            draw_menu_ia(self.base_surface, self.snapshot, q)
        draw_pergunta_troca(self.base_surface, self.pergunta_troca, q)
        if self.squads_aberto:
            draw_squads(self.base_surface, q, self.snapshot, self.squad_sel)
        if self.resultado is not None:
            draw_resultado(self.base_surface, q, *self.resultado)
        if self.ajuda_aberta:
            draw_ajuda(self.base_surface, q)
        if self.toast_message and time.monotonic() < self.toast_until:
            suspenso = self.estado_painel.linha_tempo or self.estado_painel.menu_ia or self.pergunta_troca
            # Com algo aberto no topo, o aviso desce para o pé do mapa e não cobre o que você está lendo.
            y_toast = tema.CHAT_Y - 64 if suspenso else tema.MAPA_Y + 3 * tema.G
            draw_toast(self.base_surface, self.toast_message, tone=self.toast_tone, y=y_toast)
        elif self.toast_message:
            self.toast_message = ""
        if mouse_pos is not None:
            dica = q.tooltip_em(mouse_pos)
            if dica:
                draw_tooltip(self.base_surface, dica, mouse_pos)
        conectado = bool((self.snapshot.get("messenger") or {}).get("connected"))
        if conectado != getattr(self, "_mensageiro_conectado", None):
            self._sincronizar_acoes()

    def run(self) -> int:
        pygame.init()
        pygame.font.init()
        self._create_window()
        self.running = True
        started = self.orchestrator.start()
        if not started:
            logger.error("O orquestrador não iniciou; a interface continua em modo seguro.")

        # Solicita snapshot inicial
        self.orchestrator.request_snapshot()
        self._last_snapshot_request = time.monotonic()

        clock = pygame.time.Clock()
        try:
            while self.running:
                dt = clock.tick(60) / 1000.0
                self.vida.atualizar(dt)
                for event in pygame.event.get():
                    if self.manager is not None:
                        self.manager.process_events(event)
                    self._handle_pygame_event(event)
                    self._handle_ui_event(event)
                self._consume_events()
                self._draw(self._mouse_base())

                # Snapshot periódico (backup, além da task assíncrona)
                now = time.monotonic()
                if now - self._last_snapshot_request >= 2.0:
                    self.orchestrator.request_snapshot()
                    self._last_snapshot_request = now

                if self.window is not None and self.manager is not None:
                    self.manager.update(dt)
                    tamanho = (int(BASE_WIDTH * self.scale), int(BASE_HEIGHT * self.scale))
                    if tamanho == self.base_surface.get_size():
                        scaled = self.base_surface
                    else:
                        scaled = pygame.transform.smoothscale(self.base_surface, tamanho)
                    self.window.fill(tema.COR["fundo"])
                    self.window.blit(scaled, self._offset)
                    self.manager.draw_ui(self.window)
                pygame.display.flip()
        finally:
            self.orchestrator.stop()
            pygame.quit()
            self.engine.dispose()
        return 0

    def _para_base(self, pos: tuple[int, int]) -> tuple[int, int]:
        ox, oy = self._offset
        return int((pos[0] - ox) / self.scale), int((pos[1] - oy) / self.scale)

    def _mouse_base(self) -> tuple[int, int] | None:
        if self.window is None:
            return None
        return self._para_base(pygame.mouse.get_pos())


def _self_test() -> int:
    """Executa uma verificação leve sem abrir a janela."""

    from ..ia.hardware import choose_model
    from ..ia.schemas import DirectorReply

    recommended, selected = choose_model(16.0, 8.0, ["qwen3:8b"])
    assert recommended == "qwen3:8b"
    assert selected == "qwen3:8b"
    DirectorReply.model_validate({"resposta": "ok", "acao": "TESTE", "fase": 1})

    # Testar pipeline de ofertas, caixa e relatórios
    from ..orquestrador.offers import OfferCandidate, OfferScorer

    candidate = OfferCandidate(
        name="Oferta de teste",
        niche="educacao",
        price=47.0,
        commission=9.4,
        commission_rate=0.20,
        affiliate_status="ATIVO",
        region="BR",
        source_url="http://localhost/teste",
        signals=["ctr_alto"],
    )
    score, _, _ = OfferScorer().score(candidate)
    assert 0 <= score <= 100

    print("self-test: OK")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ESCRITÓRIO DE OFERTAS")
    parser.add_argument("--scale", type=float, default=None, help="Escala inicial da janela (0,75 a 1,5)")
    parser.add_argument("--self-test", action="store_true", help="Executa verificações locais sem abrir a interface")
    args = parser.parse_args(argv)

    # Configura logging ANTES de carregar settings (para capturar logs do Settings.load)
    # Usa defaults temporários; será reconfigurado após carregar settings
    configure_logging(Path("dados") / "logs" / "escritorio.log", "INFO")

    settings = get_settings()
    configure_logging(settings.log_path, settings.log_level)

    if args.self_test:
        return _self_test()
    app = OfficeApp(settings, scale=args.scale)
    return app.run()
