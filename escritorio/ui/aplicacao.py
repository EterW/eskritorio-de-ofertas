"""Janela principal da interface nova: junta shell, telas, serviços e o loop.

Fluxo (docs/arquitetura_ui.md): cada evento do pygame passa por
``processar_evento``; cliques viram ações ``"tela:acao"`` despachadas sempre
dentro de ``CentralErros.protegido``; trabalho longo roda no ``Executor`` e a
cada frame ``atualizar`` drena os eventos para os serviços. Nada aqui chama
rede ou LLM. Uma exceção nunca fecha a janela: vira registro em
``dados/app.log`` e aviso com "Ver detalhes".
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pygame

from ..servicos.configuracoes import natal_ativo
from ..servicos.container import Servicos
from ..servicos.nsi import Notificacao
from . import area_transferencia, layout, shell, tema, tokens
from . import prefs as prefs_mod
from .componentes import Dialogo, EstadoCampo, GerenciadorToasts, Interacao, botao, desenhar_dialogo, largura_botao
from .componentes import estado_vazio, tooltip
from .erros import Aviso, CentralErros
from .estado import EstadoApp, MaquinaEstados
from .telas.agentes import TelaAgentes
from .telas.base import Contexto, Tela
from .telas.configuracoes import TelaConfiguracoes
from .telas.escritorio import TelaEscritorio
from .telas.ofertas import TelaOfertas
from .telas.radar import TelaRadar
from .telas.relatorios import TelaRelatorios
from .trabalhos import ERRO, EventoTrabalho

logger = logging.getLogger(__name__)

FPS = 60
ATRASO_TOOLTIP_S = 0.4
REPETICAO_AVISO_S = 5.0
ALFA_TRANSICAO = 200
TECLAS_TELA = (pygame.K_1, pygame.K_2, pygame.K_3, pygame.K_4, pygame.K_5, pygame.K_6)
NOMES_TRABALHO = {"nsi_analise": "Análise de oferta", "nsi_material": "Material original", "radar": "Radar"}
CONTEXTO_DESENHO = "desenho da tela"


def telas_padrao() -> list[Tela]:
    return [TelaEscritorio(), TelaOfertas(), TelaRadar(), TelaRelatorios(), TelaAgentes(), TelaConfiguracoes()]


class Aplicacao:
    """A janela inteira. ``passo`` é um frame: eventos → atualizar → renderizar."""

    def __init__(
        self,
        servicos: Servicos,
        *,
        caminho_prefs: Path,
        caminho_log: Path,
        telas: Iterable[Tela] | None = None,
        relogio: Callable[[], float] = time.monotonic,
        hoje: Callable[[], date] = date.today,
        copiar: Callable[[str], bool] = area_transferencia.copiar,
        colar: Callable[[], str] = area_transferencia.colar,
    ) -> None:
        self.servicos = servicos
        self.caminho_prefs = Path(caminho_prefs)
        self.prefs = prefs_mod.carregar(self.caminho_prefs)
        self._relogio = relogio
        self._hoje = hoje
        self.toasts = GerenciadorToasts(relogio)
        self._ultimos_avisos: dict[str, float] = {}
        self.erros = CentralErros(Path(caminho_log), self._notificar)
        self.maquina = MaquinaEstados()
        self.ui = Interacao()
        self.telas: dict[str, Tela] = {t.ident: t for t in (telas if telas is not None else telas_padrao())}
        self.ordem = list(self.telas)
        self.tela_atual = self.prefs.tela if self.prefs.tela in self.telas else self.ordem[0]
        self.dialogo: Dialogo | None = None
        self.foco: str | None = None
        self.chat = EstadoCampo(max_len=2000)
        self.quadro = tema.Quadro()
        self.quadro_sobre = tema.Quadro()
        self.layout: layout.Layout | None = None
        self.janela: pygame.Window | None = None
        self.base: pygame.Surface | None = None
        self.t = 0.0
        self._dt = 0.0
        self.rodando = False
        self.ultima_acao = ""
        self._mouse: tuple[int, int] | None = None
        self._mouse_parado_desde = 0.0
        self._pressionado = False
        self._transicao = 0.0
        self._falha_tela: dict[str, str] = {}
        self._encerrado = False
        self.ctx = Contexto(ui=self.ui, toasts=self.toasts, prefs=self.prefs, servicos=servicos,
                            abrir_dialogo=self.abrir_dialogo, ir_para=self.ir_para, copiar=copiar, colar=colar,
                            focar=self.focar)
        escritorio = self.telas.get("escritorio")
        if isinstance(escritorio, TelaEscritorio):
            escritorio.definir_zoom(self.prefs.zoom)

    # ------------------------------------------------------------------ ciclo de vida

    def abrir(self, tamanho: tuple[int, int] | None = None) -> None:
        pygame.init()
        largura, altura = tamanho or (self.prefs.largura, self.prefs.altura)
        self.janela = pygame.Window(shell.NOME_APP, (largura, altura), resizable=True)
        self.janela.minimum_size = (prefs_mod.LARGURA_MIN, prefs_mod.ALTURA_MIN)
        if self.prefs.tela_cheia and tamanho is None:
            self.erros.protegido("tela cheia", self.janela.set_fullscreen, True)
        self._ajustar()
        pygame.key.start_text_input()
        self.erros.protegido("início dos agentes", self.servicos.iniciar)
        self.maquina.ir(EstadoApp.PRONTO)
        self.rodando = True

    def executar(self) -> int:
        self.abrir()
        relogio = pygame.time.Clock()
        try:
            while self.rodando:
                dt = relogio.tick(FPS) / 1000.0
                self.passo(pygame.event.get(), dt)
                if self.janela is not None:
                    self.janela.flip()
        finally:
            self.encerrar()
            pygame.quit()
        return 0

    def passo(self, eventos: Iterable[pygame.event.Event], dt: float) -> None:
        """Um frame. Nenhuma exceção sai daqui."""
        for evento in eventos:
            self.erros.protegido("evento da janela", self.processar_evento, evento)
        self.erros.protegido("atualização", self.atualizar, dt)
        self.erros.protegido("desenho", self.renderizar)

    def encerrar(self) -> bool:
        """Cancela trabalhos, junta threads e salva preferências. Pode ser chamado mais de uma vez."""
        if self._encerrado:
            return True
        self._encerrado = True
        self.rodando = False
        self.maquina.ir(EstadoApp.ENCERRANDO)
        self.prefs.tela = self.tela_atual
        self.prefs.modo_natal = self.servicos.config.modo_natal()
        escritorio = self.telas.get("escritorio")
        if isinstance(escritorio, TelaEscritorio):
            self.prefs.zoom = escritorio.zoom
        self.erros.protegido("salvar preferências", prefs_mod.salvar, self.prefs, self.caminho_prefs)
        terminou = bool(self.erros.protegido("encerrar serviços", self.servicos.encerrar))
        self.erros.fechar()
        if self.janela is not None:
            self.janela.destroy()
            self.janela = None
        return terminou

    def _ajustar(self) -> None:
        assert self.janela is not None
        tamanho = self.janela.size
        self.base = pygame.Surface(tamanho)
        if not self.prefs.tela_cheia:
            self.prefs.largura, self.prefs.altura = tamanho

    # ------------------------------------------------------------------ avisos e ações

    def _notificar(self, aviso: Aviso) -> None:
        agora = self._relogio()
        if agora - self._ultimos_avisos.get(aviso.mensagem, -REPETICAO_AVISO_S) < REPETICAO_AVISO_S:
            return
        self._ultimos_avisos[aviso.mensagem] = agora
        self.toasts.adicionar(f"{aviso.titulo}: {aviso.mensagem}", aviso.tom, aviso.detalhes)

    def despachar(self, acao: str, dado: Any = None) -> None:
        self.erros.protegido(f"ação {acao}", self._despachar, acao, dado)

    def _despachar(self, acao: str, dado: Any) -> None:
        controle = next((c for c in reversed(self.quadro.controles + self.quadro_sobre.controles)
                         if c.acao == acao and c.dado == dado), None)
        if controle is not None and acao != "foco":
            self.ultima_acao = controle.rotulo
        globais: dict[str, Callable[[Any], None]] = {
            "foco": lambda d: self.focar(str(d)),
            "app:tela": lambda d: self.ir_para(str(d)),
            "app:natal": lambda d: self.alternar_natal(),
            "app:chat": lambda d: self.alternar_chat(),
            "app:chat_enviar": lambda d: self.enviar_chat(),
            "app:tentar_tela": lambda d: self._falha_tela.pop(str(d), None),
            "toast_fechar": lambda d: self.toasts.fechar(int(d)),
            "toast_detalhes": self._detalhes_toast,
            "dialogo_confirmar": lambda d: self.confirmar_dialogo(),
            "dialogo_cancelar": lambda d: self.fechar_dialogo(),
        }
        if acao in globais:
            globais[acao](dado)
            return
        prefixo, _, nome = acao.partition(":")
        tela = self.telas.get(prefixo)
        if tela is None:
            raise ValueError(f"Ação desconhecida: {acao}")
        if not tela.acao(self.ctx, nome, dado):
            logger.debug("Ação sem efeito: %s", acao)

    def _detalhes_toast(self, dado: Any) -> None:
        toast = self.toasts.obter(int(dado))
        if toast is None:
            return
        self.toasts.fechar(toast.ident)
        self.abrir_dialogo(Dialogo("Detalhes", toast.mensagem, detalhes=toast.detalhes, so_fechar=True))

    def abrir_dialogo(self, dialogo: Dialogo) -> None:
        self.dialogo = dialogo
        self.focar(None)

    def fechar_dialogo(self) -> None:
        self.dialogo = None

    def confirmar_dialogo(self) -> None:
        dialogo, self.dialogo = self.dialogo, None
        if dialogo is not None and dialogo.acao_confirmar and not dialogo.so_fechar:
            self.despachar(dialogo.acao_confirmar, dialogo.dado)

    def ir_para(self, ident: str) -> None:
        if ident not in self.telas:
            raise ValueError(f"Tela desconhecida: {ident}")
        if ident != self.tela_atual:
            self.tela_atual = ident
            self.prefs.tela = ident
            self._transicao = 1.0
            self.focar(None)

    def focar(self, ident: str | None) -> None:
        self.foco = ident if ident is None or self._campo(ident) is not None else None
        self.ui.foco = self.foco

    def _campo(self, ident: str | None) -> EstadoCampo | None:
        if ident is None:
            return None
        if ident == shell.ID_CHAT:
            return self.chat if self.prefs.chat_aberto else None
        return self.telas[self.tela_atual].campos().get(ident)

    def natal(self) -> bool:
        return natal_ativo(self.servicos.config.modo_natal(), self._hoje())

    def alternar_natal(self) -> None:
        novo = self.servicos.config.alternar_natal(self.natal())
        self.toasts.adicionar("Modo Natal ligado." if novo == "ligado" else "Modo Natal desligado.", "info")

    def alternar_chat(self) -> None:
        self.prefs.chat_aberto = not self.prefs.chat_aberto
        self.focar(shell.ID_CHAT if self.prefs.chat_aberto else None)

    def enviar_chat(self) -> None:
        if self.servicos.agentes.enviar_chat(self.chat.texto):
            self.chat.definir("")

    def nova_analise(self) -> None:
        self.ir_para("ofertas")
        ofertas = self.telas.get("ofertas")
        if isinstance(ofertas, TelaOfertas) and not self.servicos.nsi.rodando:
            ofertas.nova(self.ctx)

    def colar(self) -> None:
        campo = self._campo(self.foco)
        if campo is not None:
            campo.inserir(self.ctx.colar().strip())
            return
        self.ir_para("ofertas")
        ofertas = self.telas.get("ofertas")
        if isinstance(ofertas, TelaOfertas) and not self.servicos.nsi.rodando:
            ofertas.colar(self.ctx)

    def alternar_tela_cheia(self) -> None:
        assert self.janela is not None
        if self.prefs.tela_cheia:
            self.janela.set_windowed()
        else:
            self.janela.set_fullscreen(True)
        self.prefs.tela_cheia = not self.prefs.tela_cheia
        self._ajustar()

    # ------------------------------------------------------------------ eventos

    def processar_evento(self, evento: pygame.event.Event) -> None:
        tipo = evento.type
        if tipo == pygame.QUIT:
            self.rodando = False
        elif tipo in (pygame.WINDOWRESIZED, pygame.WINDOWSIZECHANGED):
            self._ajustar()
        elif tipo == pygame.MOUSEMOTION:
            self._mouse = evento.pos
            self._mouse_parado_desde = self._relogio()
            self._mouse_tela(evento)
        elif tipo == pygame.MOUSEBUTTONDOWN:
            self._mouse = evento.pos
            self._clique(evento)
        elif tipo == pygame.MOUSEBUTTONUP:
            self._pressionado = False
            self._mouse_tela(evento)
        elif tipo == pygame.MOUSEWHEEL:
            self._rolar(int(evento.y))
        elif tipo == pygame.KEYDOWN:
            self._tecla(evento)
        elif tipo == pygame.TEXTINPUT:
            campo = self._campo(self.foco)
            if campo is not None:
                campo.processar(evento)

    def _clique(self, evento: pygame.event.Event) -> None:
        if evento.button == 1:
            self._pressionado = True
            alvo = self.quadro_sobre.clique_em(evento.pos)
            if alvo is None and self.dialogo is None:
                alvo = self.quadro.clique_em(evento.pos)
            if alvo is not None:
                if alvo.acao != "foco":
                    self.focar(None)
                self.despachar(alvo.acao, alvo.dado)
                return
            self.focar(None)
        if self.dialogo is None:
            self._mouse_tela(evento)

    def _mouse_tela(self, evento: pygame.event.Event) -> None:
        if self.dialogo is not None or self.layout is None:
            return
        self.telas[self.tela_atual].mouse(self.ctx, evento, self.layout.centro)

    def _rolar(self, passos: int) -> None:
        if self._mouse is None:
            return
        ident = self.quadro_sobre.rolavel_em(self._mouse)
        if ident is None and self.dialogo is None:
            ident = self.quadro.rolavel_em(self._mouse)
        if ident == "dialogo_detalhes" and self.dialogo is not None:
            self.dialogo.rolagem.rolar(passos)
        elif ident is not None:
            self.telas[self.tela_atual].rolar(self.ctx, ident, passos)

    def _tecla(self, evento: pygame.event.Event) -> None:
        tecla, ctrl = evento.key, bool(evento.mod & pygame.KMOD_CTRL)
        if self.dialogo is not None:
            if tecla == pygame.K_ESCAPE:
                self.fechar_dialogo()
            elif tecla in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self.confirmar_dialogo()
            return
        if tecla == pygame.K_F11:
            self.alternar_tela_cheia()
            return
        if ctrl and tecla == pygame.K_n:
            self.nova_analise()
            return
        if ctrl and tecla == pygame.K_v:
            self.colar()
            return
        tela = self.telas[self.tela_atual]
        campo = self._campo(self.foco)
        if campo is not None:
            if tecla == pygame.K_ESCAPE:
                self.focar(None)
            elif tecla in (pygame.K_RETURN, pygame.K_KP_ENTER):
                if self.foco == shell.ID_CHAT:
                    self.enviar_chat()
                else:
                    tela.tecla(self.ctx, evento)
            elif tecla == pygame.K_TAB:
                self._proximo_campo()
            else:
                campo.processar(evento)
            return
        sem_mod = not evento.mod & (pygame.KMOD_CTRL | pygame.KMOD_ALT)
        if sem_mod and tecla in TECLAS_TELA and TECLAS_TELA.index(tecla) < len(self.ordem):
            self.ir_para(self.ordem[TECLAS_TELA.index(tecla)])
            return
        tela.tecla(self.ctx, evento)

    def _proximo_campo(self) -> None:
        ids = list(self.telas[self.tela_atual].campos())
        if not ids:
            return
        indice = ids.index(self.foco) + 1 if self.foco in ids else 0
        self.focar(ids[indice % len(ids)])

    # ------------------------------------------------------------------ atualização

    def atualizar(self, dt: float) -> None:
        self._dt = dt
        self.t += dt
        self.ctx.t = self.t
        self.ctx.natal = self.natal()
        for evento in self.servicos.executor.drenar():
            self.erros.protegido("evento de trabalho", self._evento_trabalho, evento)
        agentes = self.servicos.agentes
        agentes.definir_destaques(self._destaques())
        agentes.tique()
        if self.servicos.radar is not None:
            self.servicos.radar.tique()
        agentes.animar(dt)
        for aviso in agentes.tirar_avisos():
            if aviso.texto:
                self.toasts.adicionar(aviso.texto, aviso.tom)
        self.telas[self.tela_atual].atualizar(self.ctx, dt)
        if self.foco is not None and self._campo(self.foco) is None:
            self.focar(None)
        self._transicao = max(0.0, self._transicao - dt * 1000.0 / tokens.ANIM_TELA_MS)
        self.maquina.sincronizar(dialogo=self.dialogo is not None, ocupado=self.servicos.executor.algum_rodando())

    def _evento_trabalho(self, evento: EventoTrabalho) -> None:
        nota: Notificacao | None = None
        if evento.trabalho.startswith("nsi"):
            nota = self.servicos.nsi.ao_evento(evento)
        elif self.servicos.radar is not None and evento.trabalho.startswith("radar"):
            nota = self.servicos.radar.ao_evento(evento)
        if nota is None and evento.tipo == ERRO:
            nota = Notificacao(evento.mensagem, "perigo", evento.detalhe, registrar=True)
        if nota is None:
            return
        if nota.registrar:
            self.erros.registrar_texto(NOMES_TRABALHO.get(evento.trabalho, evento.trabalho), nota.texto, nota.detalhes)
        else:
            self.toasts.adicionar(nota.texto, nota.tom, nota.detalhes)

    def _destaques(self) -> dict[str, str]:
        """Quem trabalha agora na análise/no Radar: o agente vai para a mesa e acende o monitor."""
        destaques: dict[str, str] = {}
        nsi = self.servicos.nsi
        agente = nsi.agente_ativo()
        if agente:
            destaques[agente] = f"Análise de oferta: {nsi.rotulo_etapa_atual()}"
        radar = self.servicos.agente_radar_ativo()
        if radar:
            destaques[radar] = "Lendo reclamações no Reclame Aqui"
        return destaques

    # ------------------------------------------------------------------ desenho

    def renderizar(self) -> None:
        if self.base is None or self.janela is None:
            return
        tela = self.telas[self.tela_atual]
        largura, altura = self.base.get_size()
        lay = layout.calcular_layout(largura, altura, chat_aberto=self.prefs.chat_aberto,
                                     painel_direito=tela.tem_painel_direito(self.ctx))
        self.layout = lay
        sup = self.base
        sup.fill(tokens.COR["fundo"])
        natal = self.natal()
        q = tema.Quadro()
        self.ui.novo_frame(None if self.dialogo else self._mouse, self._pressionado, self._dt)
        tema.com_regiao(q, "centro", lambda: self._desenhar_regiao(sup, q, tela, lay.centro, direito=False))
        if lay.direito is not None:
            direito = lay.direito
            tema.com_regiao(q, "direito", lambda: self._desenhar_regiao(sup, q, tela, direito, direito=True))
        if self._transicao > 0:
            veu = pygame.Surface(lay.centro.size, pygame.SRCALPHA)
            veu.fill((*tokens.COR["fundo"], int(ALFA_TRANSICAO * self._transicao)))
            sup.blit(veu, lay.centro.topleft)
        if lay.chat is not None:
            chat = lay.chat
            tema.com_regiao(q, "chat", lambda: self._desenhar_chat(sup, q, chat))
        tema.com_regiao(q, "topo", lambda: self._desenhar_topo(sup, q, lay.topo, tela, natal))
        tema.com_regiao(q, "menu", lambda: shell.desenhar_menu(
            sup, q, self.ui, lay.menu, self._itens_menu(), self.tela_atual, compacto=lay.menu_compacto, natal=natal))
        tema.com_regiao(q, "inferior", lambda: self._desenhar_inferior(sup, q, lay.inferior))
        self.quadro = q
        self._sobreposicoes(sup, lay)
        superficie = self.janela.get_surface()
        if superficie.get_size() == sup.get_size():
            superficie.blit(sup, (0, 0))
        else:
            superficie.blit(pygame.transform.smoothscale(sup, superficie.get_size()), (0, 0))

    def _desenhar_regiao(self, sup: pygame.Surface, q: tema.Quadro, tela: Tela, area: pygame.Rect, *,
                         direito: bool) -> None:
        chave = f"{tela.ident}:{'direito' if direito else 'centro'}"
        anterior = sup.get_clip()
        sup.set_clip(area)
        try:
            if chave in self._falha_tela:
                self._estado_falha(sup, q, area, chave, self._falha_tela[chave])
                return
            margem = area if direito or tela.ident == "escritorio" else area.inflate(-2 * tokens.E5, -2 * tokens.E5)
            try:
                if direito:
                    tela.desenhar_direito(sup, q, self.ctx, margem)
                else:
                    tela.desenhar(sup, q, self.ctx, margem)
            except Exception as exc:
                aviso = self.erros.registrar(CONTEXTO_DESENHO, exc)
                self._falha_tela[chave] = aviso.mensagem
        finally:
            sup.set_clip(anterior)

    def _estado_falha(self, sup: pygame.Surface, q: tema.Quadro, area: pygame.Rect, chave: str,
                      mensagem: str) -> None:
        pygame.draw.rect(sup, tokens.COR["painel"], area)
        estado_vazio(sup, q, area, "Esta tela encontrou um erro", f"{mensagem} — detalhes em dados/app.log")
        w = largura_botao("Tentar de novo")
        r = pygame.Rect(area.centerx - w // 2, area.centery + 2 * tokens.E5, w, tokens.ALTURA_BOTAO)
        botao(sup, q, self.ui, r, "Tentar de novo", "app:tentar_tela", chave, variante="primario")

    def _desenhar_topo(self, sup: pygame.Surface, q: tema.Quadro, rect: pygame.Rect, tela: Tela, natal: bool) -> None:
        rodando = self.servicos.executor.rodando_agora()
        ocupado = ", ".join(NOMES_TRABALHO.get(n, n) for n in rodando)
        shell.desenhar_topo(sup, q, self.ui, rect, titulo_tela=tela.titulo,
                            trabalhando=self.servicos.agentes.trabalhando(), ocupado=ocupado, natal=natal,
                            relogio=datetime.now().strftime("%H:%M"), t=self.t)

    def _desenhar_inferior(self, sup: pygame.Surface, q: tema.Quadro, rect: pygame.Rect) -> None:
        estado = self.maquina.atual
        if estado is EstadoApp.OCUPADO:
            nomes = ", ".join(NOMES_TRABALHO.get(n, n) for n in self.servicos.executor.rodando_agora())
            status, tom = f"Trabalhando: {nomes}" if nomes else "Trabalhando", "alerta"
        elif estado is EstadoApp.DIALOGO:
            status, tom = "Aguardando sua confirmação", "destaque"
        else:
            status, tom = "Pronto", "sucesso"
        shell.desenhar_inferior(sup, q, rect, status=status, tom=tom, ultima_acao=self.ultima_acao)

    def _desenhar_chat(self, sup: pygame.Surface, q: tema.Quadro, rect: pygame.Rect) -> None:
        estado = self.servicos.agentes.estado
        dados = shell.DadosChat(self.prefs.chat_aberto, [(m.autor, m.texto) for m in estado.mensagens],
                                estado.pensando, self.chat)
        shell.desenhar_chat(sup, q, self.ui, rect, dados, self.t)

    def _itens_menu(self) -> list[shell.ItemMenu]:
        return [shell.ItemMenu(t.ident, t.titulo, t.icone, str(i + 1)) for i, t in enumerate(self.telas.values())]

    def _sobreposicoes(self, sup: pygame.Surface, lay: layout.Layout) -> None:
        qs = tema.Quadro(regiao="sobre")
        self.ui.novo_frame(self._mouse, self._pressionado, 0.0)
        area_toasts = pygame.Rect(lay.centro.x, lay.topo.bottom, lay.janela.width - lay.centro.x,
                                  lay.inferior.y - lay.topo.bottom - (lay.chat.height if lay.chat else 0))
        if self.dialogo is None:
            self.toasts.desenhar(sup, qs, self.ui, area_toasts)
        else:
            desenhar_dialogo(sup, qs, self.ui, lay.janela, self.dialogo)
        self.quadro_sobre = qs
        self._tooltip(sup, lay)

    def _tooltip(self, sup: pygame.Surface, lay: layout.Layout) -> None:
        if self._mouse is None or self._relogio() - self._mouse_parado_desde < ATRASO_TOOLTIP_S:
            return
        texto = self.quadro_sobre.tooltip_em(self._mouse)
        if texto is None and self.dialogo is None:
            texto = self.quadro.tooltip_em(self._mouse)
        if texto:
            tooltip(sup, lay.janela, self._mouse, texto)

    # ------------------------------------------------------------------ utilidades para testes e capturas

    def capturar(self, caminho: Path) -> Path:
        """Salva o que está na janela (o mesmo caminho do loop: base → janela)."""
        assert self.janela is not None
        caminho = Path(caminho)
        caminho.parent.mkdir(parents=True, exist_ok=True)
        pygame.image.save(self.janela.get_surface(), str(caminho))
        return caminho

    def redimensionar(self, largura: int, altura: int) -> None:
        assert self.janela is not None
        self.janela.size = (largura, altura)
        self._ajustar()
