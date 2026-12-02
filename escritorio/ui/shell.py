"""Molduras da janela principal: barra superior, menu lateral, barra inferior e chat.

Funções de desenho imediato, sem estado próprio: a ``Aplicacao`` passa o que
mostrar e elas registram os cliques no ``Quadro`` (ações ``app:*``).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import pygame

from . import tema, tokens
from .componentes import EstadoCampo, botao, campo, largura_botao
from .componentes.base import Interacao
from .componentes.icones import icone

NOME_APP = "Escritório de Ofertas"
ICONE_MENU = 20
ITEM_MENU_H = 40
PULSO_HZ = 1.4
RAIO_PONTO = 4
FAIXA_NATAL_H = 3
SEGMENTO_NATAL = 12
CORES_NATAL = ("natal_vermelho", "natal_verde", "natal_dourado")
ID_CHAT = "app:chat"
ENVIAR_W = 88
AUTORES = {"voce": ("Você", "destaque"), "diretor": ("Diretor", "sucesso"), "sistema": ("Sistema", "alerta")}
ATALHOS = "Ctrl+N nova análise · Ctrl+V cola link · 1–6 telas · F11 tela cheia · Esc fecha"


@dataclass(slots=True, frozen=True)
class ItemMenu:
    ident: str
    titulo: str
    icone: str
    atalho: str


def desenhar_topo(sup: pygame.Surface, q: tema.Quadro, ui: Interacao, rect: pygame.Rect, *, titulo_tela: str,
                  trabalhando: int, ocupado: str, natal: bool, relogio: str, t: float) -> None:
    pygame.draw.rect(sup, tokens.COR["painel"], rect)
    pygame.draw.line(sup, tokens.COR["borda"], (rect.x, rect.bottom - 1), (rect.right, rect.bottom - 1))
    if natal:
        _faixa_natal(sup, pygame.Rect(rect.x, rect.bottom - FAIXA_NATAL_H, rect.width, FAIXA_NATAL_H), t)
    x = rect.x + tokens.E4
    f_tit = tema.fonte(tokens.T_SUB, negrito=True)
    meio = rect.centery - f_tit.get_height() // 2
    nome = tema.texto(sup, q, NOME_APP, (x, meio), tam=tokens.T_SUB, negrito=True)
    sep = nome.right + tokens.E3
    pygame.draw.line(sup, tokens.COR["borda"], (sep, rect.y + tokens.E3), (sep, rect.bottom - tokens.E3))
    tema.texto(sup, q, titulo_tela, (sep + tokens.E3, meio), tam=tokens.T_SUB, cor="texto_suave")

    direita = rect.right - tokens.E4
    f = tema.fonte(tokens.T_CORPO)
    relogio_r = tema.texto(sup, q, relogio, (direita, rect.centery - f.get_height() // 2), negrito=True,
                           alinhar="dir")
    lado = tokens.ALTURA_BOTAO
    natal_r = pygame.Rect(relogio_r.x - tokens.E4 - lado, rect.centery - lado // 2, lado, lado)
    botao(sup, q, ui, natal_r, "Modo Natal", "app:natal", variante="icone", icone_nome="floco", ativo=natal,
          tooltip="Desligar o modo Natal" if natal else "Ligar o modo Natal")
    texto_ativ = f"{trabalhando} agente{'s' if trabalhando != 1 else ''} trabalhando"
    if ocupado:
        texto_ativ += f" · {ocupado}"
    ativ_r = tema.texto(sup, q, texto_ativ, (natal_r.x - tokens.E4, rect.centery - f.get_height() // 2),
                        cor="texto_suave", alinhar="dir", largura_max=max(0, natal_r.x - sep - 240))
    ativo = trabalhando > 0 or bool(ocupado)
    pulso = 0.5 + 0.5 * math.sin(t * PULSO_HZ * 2 * math.pi) if ativo else 0.0
    cor = tokens.misturar(tokens.COR["texto_suave"], tokens.COR["sucesso"], pulso if ativo else 0.0)
    pygame.draw.circle(sup, cor, (ativ_r.x - tokens.E3, rect.centery), RAIO_PONTO)


def _faixa_natal(sup: pygame.Surface, rect: pygame.Rect, t: float) -> None:
    deslocamento = int(t * SEGMENTO_NATAL) % (SEGMENTO_NATAL * len(CORES_NATAL))
    x = rect.x - deslocamento
    i = 0
    while x < rect.right:
        seg = pygame.Rect(x, rect.y, SEGMENTO_NATAL, rect.height).clip(rect)
        if seg.width > 0:
            pygame.draw.rect(sup, tokens.COR[CORES_NATAL[i % len(CORES_NATAL)]], seg)
        x += SEGMENTO_NATAL
        i += 1


def desenhar_menu(sup: pygame.Surface, q: tema.Quadro, ui: Interacao, rect: pygame.Rect, itens: list[ItemMenu],
                  atual: str, *, compacto: bool, natal: bool) -> None:
    pygame.draw.rect(sup, tokens.COR["painel"], rect)
    pygame.draw.line(sup, tokens.COR["borda"], (rect.right - 1, rect.y), (rect.right - 1, rect.bottom))
    y = rect.y + tokens.E3
    for item in itens:
        r = pygame.Rect(rect.x + tokens.E2, y, rect.width - 2 * tokens.E2, ITEM_MENU_H)
        _item_menu(sup, q, ui, r, item, item.ident == atual, compacto, natal)
        y += ITEM_MENU_H + tokens.E1


def _item_menu(sup: pygame.Surface, q: tema.Quadro, ui: Interacao, r: pygame.Rect, item: ItemMenu, ativo: bool,
               compacto: bool, natal: bool) -> None:
    ident = f"menu:{item.ident}"
    ui.estado(ident, r)
    hover = ui.progresso_hover(ident)
    fundo = tokens.misturar(tokens.COR["painel"], tokens.HOVER, hover)
    if ativo:
        fundo = tokens.misturar(tokens.COR["painel_alto"], tokens.COR["destaque"], 0.18)
    pygame.draw.rect(sup, fundo, r, border_radius=tokens.RAIO_P)
    if ativo:
        faixa = tokens.COR["natal_vermelho"] if natal else tokens.COR["destaque"]
        pygame.draw.rect(sup, faixa, pygame.Rect(r.x, r.y + tokens.E2, tokens.E1 - 1, r.height - 2 * tokens.E2),
                         border_radius=2)
    cor = tokens.COR["texto"] if ativo or hover > 0 else tokens.COR["texto_suave"]
    area_icone = pygame.Rect(0, 0, ICONE_MENU, ICONE_MENU)
    if compacto:
        area_icone.center = r.center
        q.tooltip(r, f"{item.titulo} ({item.atalho})")
    else:
        area_icone.midleft = (r.x + tokens.E3, r.centery)
        f = tema.fonte(tokens.T_CORPO, negrito=ativo)
        tema.texto(sup, q, item.titulo, (area_icone.right + tokens.E3, r.centery - f.get_height() // 2), cor=cor,
                   negrito=ativo, largura_max=r.right - area_icone.right - 2 * tokens.E3 - tokens.E4)
        f_atalho = tema.fonte(tokens.T_LEGENDA)
        tema.texto(sup, q, item.atalho, (r.right - tokens.E3, r.centery - f_atalho.get_height() // 2),
                   cor="texto_suave", tam=tokens.T_LEGENDA, alinhar="dir")
    icone(sup, item.icone, area_icone, cor)
    q.controle(r, "app:tela", item.ident, item.titulo, True)


def desenhar_inferior(sup: pygame.Surface, q: tema.Quadro, rect: pygame.Rect, *, status: str, tom: str,
                      ultima_acao: str) -> None:
    pygame.draw.rect(sup, tokens.COR["painel"], rect)
    pygame.draw.line(sup, tokens.COR["borda"], rect.topleft, (rect.right, rect.y))
    f = tema.fonte(tokens.T_LEGENDA)
    y = rect.centery - f.get_height() // 2
    x = rect.x + tokens.E4
    pygame.draw.circle(sup, tokens.COR.get(tom, tokens.COR["texto_suave"]), (x + RAIO_PONTO, rect.centery), RAIO_PONTO)
    st = tema.texto(sup, q, status, (x + 2 * RAIO_PONTO + tokens.E2, y), tam=tokens.T_LEGENDA, negrito=True)
    atalhos_w = f.size(ATALHOS)[0]
    disponivel = rect.right - tokens.E4 - atalhos_w - st.right - 2 * tokens.E5
    if disponivel < atalhos_w // 3:
        disponivel = rect.right - st.right - 2 * tokens.E5
        atalhos = ""
    else:
        atalhos = ATALHOS
    if ultima_acao:
        tema.texto(sup, q, f"Última ação: {ultima_acao}", (st.right + tokens.E5, y), tam=tokens.T_LEGENDA,
                   cor="texto_suave", largura_max=disponivel)
    if atalhos:
        tema.texto(sup, q, atalhos, (rect.right - tokens.E4, y), tam=tokens.T_LEGENDA, cor="texto_suave",
                   alinhar="dir")


@dataclass(slots=True)
class DadosChat:
    aberto: bool
    mensagens: list[tuple[str, str]]  # (autor, texto)
    pensando: bool
    campo: EstadoCampo


def desenhar_chat(sup: pygame.Surface, q: tema.Quadro, ui: Interacao, rect: pygame.Rect, dados: DadosChat,
                  t: float) -> None:
    pygame.draw.rect(sup, tokens.COR["painel"], rect)
    pygame.draw.line(sup, tokens.COR["borda"], rect.topleft, (rect.right, rect.y))
    cabeca = pygame.Rect(rect.x, rect.y, rect.width, min(rect.height, tokens.ALTURA_BOTAO))
    f = tema.fonte(tokens.T_CORPO, negrito=True)
    area_icone = pygame.Rect(cabeca.x + tokens.E4, cabeca.centery - 8, 16, 16)
    icone(sup, "chat", area_icone, tokens.COR["texto_suave"])
    titulo = "Chat com o Diretor"
    if dados.pensando:
        titulo += " · pensando" + "." * (1 + int(t * 2) % 3)
    tema.texto(sup, q, titulo, (area_icone.right + tokens.E2, cabeca.centery - f.get_height() // 2), negrito=True,
               largura_max=cabeca.width // 2)
    rotulo = "Recolher" if dados.aberto else "Abrir chat"
    w = largura_botao(rotulo, icone_nome="seta_baixo" if dados.aberto else "seta_cima")
    alternar = pygame.Rect(cabeca.right - tokens.E2 - w, cabeca.y + 2, w, cabeca.height - 4)
    botao(sup, q, ui, alternar, rotulo, "app:chat", variante="fantasma",
          icone_nome="seta_baixo" if dados.aberto else "seta_cima")
    if not dados.aberto:
        return
    entrada_y = rect.bottom - tokens.E2 - tokens.ALTURA_CAMPO
    corpo = pygame.Rect(rect.x + tokens.E4, cabeca.bottom + tokens.E1, rect.width - 2 * tokens.E4,
                        entrada_y - cabeca.bottom - tokens.E2)
    _mensagens(sup, q, corpo, dados.mensagens)
    entrada = pygame.Rect(rect.x + tokens.E4, entrada_y, rect.width - 3 * tokens.E4 - ENVIAR_W,
                          tokens.ALTURA_CAMPO)
    if not dados.campo.placeholder:
        dados.campo.placeholder = "Pergunte ao Diretor (Enter envia)…"
    campo(sup, q, ui, pygame.Rect(entrada.x, entrada.y, entrada.width, tokens.ALTURA_CAMPO), dados.campo, ID_CHAT,
          t=t)
    botao(sup, q, ui, pygame.Rect(entrada.right + tokens.E4, entrada.y, ENVIAR_W, tokens.ALTURA_BOTAO), "Enviar",
          "app:chat_enviar", variante="primario", desabilitado=not dados.campo.texto.strip())


def _mensagens(sup: pygame.Surface, q: tema.Quadro, corpo: pygame.Rect, mensagens: list[tuple[str, str]]) -> None:
    f = tema.fonte(tokens.T_CORPO)
    altura_linha = f.get_linesize()
    if not mensagens:
        tema.texto(sup, q, "Converse com o Diretor sobre o dia, as ofertas ou os relatórios.",
                   (corpo.x, corpo.y + tokens.E1), cor="texto_suave", largura_max=corpo.width)
        return
    rotulo_w = tema.fonte(tokens.T_CORPO, negrito=True).size("Diretor ")[0] + tokens.E2
    linhas: list[tuple[str, str, str]] = []  # (autor exibido, cor, texto)
    for autor, texto in mensagens:
        nome, cor = AUTORES.get(autor, (autor, "texto_suave"))
        for i, linha in enumerate(tema.quebrar_linhas(f, texto, corpo.width - rotulo_w)):
            linhas.append((nome if i == 0 else "", cor, linha))
    cabem = max(0, corpo.height // altura_linha)
    y = corpo.y
    for nome, cor, linha in linhas[-cabem:] if cabem else []:
        if nome:
            tema.texto(sup, q, nome, (corpo.x, y), cor=cor, negrito=True)
        tema.texto(sup, q, linha, (corpo.x + rotulo_w, y), largura_max=corpo.width - rotulo_w)
        y += altura_linha
