"""Tela Relatórios: busca, filtro por veredito, visualizador, pasta, exportar e excluir."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pygame

from ...servicos.relatorios import FILTRO_TODOS, TIPOS, InfoRelatorio
from ...servicos.nsi import TOM_VEREDITO
from .. import tema, tokens
from ..componentes import (
    Dialogo,
    EstadoCampo,
    EstadoLista,
    EstadoRolagem,
    ItemLista,
    altura_campo,
    botao,
    campo,
    cartao,
    estado_vazio,
    largura_botao,
    lista,
    segmentado,
    texto_rolavel,
)
from .base import Contexto, TelaBase, cabecalho

ID_BUSCA = "relatorios:busca"
LISTA_W = 360
INTERVALO_ATUALIZAR_S = 3.0
FILTROS = [(FILTRO_TODOS, "Todos"), ("VALE TESTAR", "Vale"), ("TESTAR COM CAUTELA", "Cautela"),
           ("NÃO VALE", "Não vale"), ("DADOS INSUFICIENTES", "Insuf.")]


class TelaRelatorios(TelaBase):
    ident = "relatorios"
    titulo = "Relatórios"
    icone = "relatorios"

    def __init__(self) -> None:
        self.busca = EstadoCampo(placeholder="Buscar por nome ou tipo…")
        self.filtro = FILTRO_TODOS
        self.tipo = FILTRO_TODOS
        self.sel = EstadoLista()
        self.rolagem = EstadoRolagem()
        self.itens: list[InfoRelatorio] = []
        self._chave: tuple[str, str] | None = None
        self._atualizado_em = -INTERVALO_ATUALIZAR_S
        self._conteudo: tuple[Path, str] | None = None
        self.erro = ""

    def _atualizar_lista(self, ctx: Contexto, forcar: bool = False) -> None:
        chave = (self.busca.texto, self.filtro, self.tipo)
        if not forcar and chave == self._chave and ctx.t - self._atualizado_em < INTERVALO_ATUALIZAR_S:
            return
        self._chave, self._atualizado_em = chave, ctx.t
        try:
            self.itens = ctx.servicos.relatorios.listar(self.busca.texto, self.filtro, self.tipo)
            self.erro = ""
        except OSError as exc:
            self.itens, self.erro = [], f"Não consegui ler a pasta de relatórios: {exc}"
        pedido = getattr(ctx.servicos, "relatorio_selecionado", None)
        if pedido is not None:
            self.sel.selecionado = str(pedido)
            ctx.servicos.relatorio_selecionado = None
        if self.sel.selecionado and not any(str(i.caminho) == self.sel.selecionado for i in self.itens):
            self.sel.selecionado = None

    def selecionado(self) -> InfoRelatorio | None:
        return next((i for i in self.itens if str(i.caminho) == self.sel.selecionado), None)

    # ------------------------------------------------------------------ desenho

    def desenhar(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, area: pygame.Rect) -> None:
        self._atualizar_lista(ctx)
        y = cabecalho(sup, q, area, "Relatórios", f"Pasta: {ctx.servicos.relatorios.pasta}")
        esquerda = pygame.Rect(area.x, y, min(LISTA_W, area.width // 2), area.bottom - y)
        direita = pygame.Rect(esquerda.right + tokens.E4, y, area.right - esquerda.right - tokens.E4, area.bottom - y)
        campo(sup, q, ctx.ui, pygame.Rect(esquerda.x, esquerda.y, esquerda.width, altura_campo(False)), self.busca,
              ID_BUSCA, t=ctx.t)
        fy = esquerda.y + altura_campo(False)
        segmentado(sup, q, ctx.ui, pygame.Rect(esquerda.x, fy, esquerda.width, tokens.ALTURA_BOTAO), list(TIPOS),
                   self.tipo, "relatorios:tipo")
        fy += tokens.ALTURA_BOTAO + tokens.E2
        segmentado(sup, q, ctx.ui, pygame.Rect(esquerda.x, fy, esquerda.width, tokens.ALTURA_BOTAO), FILTROS,
                   self.filtro, "relatorios:filtro", desabilitado=self.tipo not in (FILTRO_TODOS, "ofertas"))
        lista_rect = pygame.Rect(esquerda.x, fy + tokens.ALTURA_BOTAO + tokens.E3, esquerda.width,
                                 esquerda.bottom - fy - tokens.ALTURA_BOTAO - tokens.E3)
        itens = [ItemLista(str(i.caminho), i.titulo, f"{i.tipo} · {i.data:%d/%m/%Y %H:%M}", i.veredito,
                           TOM_VEREDITO.get(i.veredito, "neutro")) for i in self.itens]
        if self.erro:
            pygame.draw.rect(sup, tokens.COR["painel"], lista_rect, border_radius=tokens.RAIO_P)
            estado_vazio(sup, q, lista_rect, "Erro ao listar", self.erro)
        else:
            lista(sup, q, ctx.ui, lista_rect, itens, self.sel, "relatorios:sel", "relatorios:lista",
                  vazio="Nenhum relatório", dica_vazio="Rode uma análise de ofertas para gerar o primeiro.")
        self._visualizador(sup, q, ctx, direita)

    def _visualizador(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, rect: pygame.Rect) -> None:
        item = self.selecionado()
        barra = pygame.Rect(rect.x, rect.y, rect.width, tokens.ALTURA_BOTAO)
        x = barra.x
        for rotulo, acao, icone_nome, variante, desab in (
            ("Abrir pasta", "relatorios:abrir_pasta", "pasta", "secundario", False),
            ("Exportar JSON", "relatorios:exportar", "exportar", "secundario", item is None or not item.json.exists()),
            ("Excluir", "relatorios:excluir", "lixeira", "perigo", item is None),
        ):
            w = largura_botao(rotulo, icone_nome=icone_nome)
            botao(sup, q, ctx.ui, pygame.Rect(x, barra.y, w, barra.height), rotulo, acao, variante=variante,
                  icone_nome=icone_nome, desabilitado=desab)
            x += w + tokens.E2
        corpo = pygame.Rect(rect.x, barra.bottom + tokens.E3, rect.width, rect.bottom - barra.bottom - tokens.E3)
        interno = cartao(sup, q, corpo, item.titulo if item else None, elevado=False)
        if item is None:
            estado_vazio(sup, q, interno, "Selecione um relatório", "O conteúdo aparece aqui.")
            return
        if self._conteudo is None or self._conteudo[0] != item.caminho:
            try:
                self._conteudo = (item.caminho, ctx.servicos.relatorios.ler(item.caminho))
            except OSError as exc:
                self._conteudo = (item.caminho, f"# Erro\n\nNão consegui ler o arquivo: {exc}")
            self.rolagem.ao_topo()
        texto_rolavel(sup, q, interno, self._conteudo[1], self.rolagem, "relatorios:texto")

    # ------------------------------------------------------------------ ações

    def acao(self, ctx: Contexto, nome: str, dado: Any) -> bool:
        servico = ctx.servicos.relatorios
        item = self.selecionado()
        if nome == "filtro":
            self.filtro = str(dado)
        elif nome == "tipo":
            self.tipo = str(dado)
            if self.tipo not in (FILTRO_TODOS, "ofertas"):
                self.filtro = FILTRO_TODOS
            self._atualizar_lista(ctx, forcar=True)
        elif nome == "sel":
            self.sel.selecionado = str(dado)
        elif nome == "abrir_pasta":
            servico.abrir_pasta(item.caminho if item else None)
        elif nome == "exportar" and item is not None:
            alvo = servico.exportar_json(item.caminho, ctx.servicos.pasta_exportacao)
            ctx.avisar(f"JSON exportado para {alvo}", "sucesso")
        elif nome == "excluir" and item is not None:
            ctx.abrir_dialogo(Dialogo("Excluir relatório?", f"{item.titulo} (.md e .json) será apagado do disco. "
                                      "Não dá para desfazer.", "relatorios:excluir_confirmado", item.caminho,
                                      rotulo_confirmar="Excluir", perigo=True))
        elif nome == "excluir_confirmado":
            servico.excluir(Path(dado))
            self.sel.selecionado = None
            self._conteudo = None
            self._atualizar_lista(ctx, forcar=True)
            ctx.avisar("Relatório excluído.", "sucesso")
        else:
            return False
        return True

    def tecla(self, ctx: Contexto, evento: pygame.event.Event) -> bool:
        if evento.type == pygame.KEYDOWN and evento.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self._atualizar_lista(ctx, forcar=True)
            return True
        return False

    def rolar(self, ctx: Contexto, ident: str, passos: int) -> bool:
        if ident == "relatorios:lista":
            self.sel.rolar(passos)
        elif ident == "relatorios:texto":
            self.rolagem.rolar(passos)
        else:
            return False
        return True

    def campos(self) -> dict[str, EstadoCampo]:
        return {ID_BUSCA: self.busca}
