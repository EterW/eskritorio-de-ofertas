"""Tela Radar: reclamações em alta no Reclame Aqui → ranking de produtos e distribuição aos agentes.

Só fala com ``ServicoRadar`` (coleta e importação rodam no executor). Três
áreas: barra de ações + filtros, tabela do ranking e painel do produto à
direita (volume por dia, categorias, plataformas, ações e o que cada agente
recebeu). "Configurar plataformas" troca a tabela pela lista de plataformas.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pygame

from ...orquestrador.radar_analise import (
    CLASSE_ALERTA,
    CLASSE_INSUFICIENTE,
    CLASSE_OBSERVAR,
    CLASSE_OPORTUNIDADE,
    ItemRanking,
)
from ...orquestrador.radar_distribuicao import link_biblioteca_anuncios
from ...servicos.radar import PERIODOS, ServicoRadar
from .. import tema, tokens
from ..componentes import (
    Dialogo,
    EstadoCampo,
    EstadoLista,
    ItemLista,
    altura_campo,
    badge,
    botao,
    campo,
    cartao,
    estado_vazio,
    largura_botao,
    lista,
    painel,
    segmentado,
)
from ..componentes.base import cor_tom
from .base import Contexto, TelaBase, cabecalho

ID_BUSCA = "radar:busca"
ID_NOME = "radar:nome"
ID_SLUG = "radar:slug"
TODAS = ""
TOM_CLASSE = {CLASSE_OPORTUNIDADE: "sucesso", CLASSE_OBSERVAR: "info", CLASSE_ALERTA: "perigo",
              CLASSE_INSUFICIENTE: "neutro"}
FILTRO_CLASSES = [(TODAS, "Todas"), (CLASSE_OPORTUNIDADE, "Oportunidade"), (CLASSE_OBSERVAR, "Observar"),
                  (CLASSE_ALERTA, "Alerta"), (CLASSE_INSUFICIENTE, "Insuf.")]
FILTRO_PERIODOS = [(p, f"{p} dias") for p in PERIODOS]
FILTRO_ORDENS = [("nota", "Nota"), ("volume", "Volume"), ("crescimento", "Crescimento"), ("produto", "Nome")]
BARRAS_ALTURA = 56
BARRA_LARGURA_MAX = 18
MAX_CATEGORIAS = 5
MAX_ENVIOS = 6
LINHA = tokens.T_CORPO + tokens.E2


def _quando(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%d/%m %H:%M")
    except ValueError:
        return "nunca"


class TelaRadar(TelaBase):
    ident = "radar"
    titulo = "Radar"
    icone = "radar"

    def __init__(self) -> None:
        self.busca = EstadoCampo(placeholder="Nome do produto…")
        self.nome = EstadoCampo(placeholder="Ex.: Monetizze", max_len=60)
        self.slug = EstadoCampo(placeholder="o trecho depois de /empresa/", max_len=60)
        self.periodo = PERIODOS[1]
        self.classe = TODAS
        self.plataforma = TODAS
        self.ordem = "nota"
        self.sel = EstadoLista()
        self.config_aberta = False

    # ------------------------------------------------------------------ dados

    def _ranking(self, radar: ServicoRadar) -> list[ItemRanking]:
        return radar.ranking(periodo=self.periodo, plataforma=self.plataforma, classe=self.classe,
                             busca=self.busca.texto, ordem=self.ordem)

    def _selecionado(self, radar: ServicoRadar) -> ItemRanking | None:
        if not self.sel.selecionado:
            return None
        return radar.item(self.sel.selecionado, periodo=max(PERIODOS))

    # ------------------------------------------------------------------ desenho

    def desenhar(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, area: pygame.Rect) -> None:
        radar: ServicoRadar | None = ctx.servicos.radar
        if radar is None:
            estado_vazio(sup, q, area, "Radar indisponível", "O serviço do Radar não foi carregado.")
            return
        y = cabecalho(sup, q, area, "Radar de Reclamações",
                      f"{radar.lidas(3)} reclamações lidas nos últimos 3 dias")
        situacao = f"Última atualização: {_quando(radar.estado.ultima_atualizacao)}"
        if radar.rodando:
            situacao += f" · trabalhando{': ' + radar.estado.plataforma_atual if radar.estado.plataforma_atual else ''}"
        elif radar.pausado:
            situacao += " · agenda pausada"
        tema.texto(sup, q, situacao, (area.x, y), cor="texto_suave", tam=tokens.T_LEGENDA, largura_max=area.width)
        y += tokens.T_LEGENDA + tokens.E3
        y = self._aviso(sup, q, radar, area, y)
        y = self._acoes(sup, q, ctx, radar, area, y)
        resto = pygame.Rect(area.x, y, area.width, area.bottom - y)
        if self.config_aberta:
            self._plataformas(sup, q, ctx, radar, resto)
        else:
            self._tabela(sup, q, ctx, radar, resto)

    def _aviso(self, sup: pygame.Surface, q: tema.Quadro, radar: ServicoRadar, area: pygame.Rect, y: int) -> int:
        aviso = radar.aviso_modo()
        if not aviso:
            return y
        fonte = tema.fonte(tokens.T_LEGENDA)
        linhas = tema.quebrar_linhas(fonte, aviso, area.width - 2 * tokens.E3)
        caixa = pygame.Rect(area.x, y, area.width, len(linhas) * (fonte.get_height() + 2) + 2 * tokens.E2)
        pygame.draw.rect(sup, tokens.COR["painel"], caixa, border_radius=tokens.RAIO_P)
        pygame.draw.rect(sup, cor_tom("alerta"), caixa, width=tokens.BORDA, border_radius=tokens.RAIO_P)
        for i, linha in enumerate(linhas):
            tema.texto(sup, q, linha, (caixa.x + tokens.E3, caixa.y + tokens.E2 + i * (fonte.get_height() + 2)),
                       cor=cor_tom("alerta"), tam=tokens.T_LEGENDA)
        return caixa.bottom + tokens.E3

    def _acoes(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, radar: ServicoRadar,
               area: pygame.Rect, y: int) -> int:
        botoes = (
            ("Atualizar agora", "radar:atualizar", "atualizar", "primario", radar.rodando,
             "Lê as plataformas ativas agora (só se a coleta automática estiver ligada)"),
            ("Retomar" if radar.pausado else "Pausar", "radar:pausar", "play" if radar.pausado else "pausa",
             "secundario", False, "Pausa ou retoma a atualização diária"),
            ("Configurar plataformas", "radar:config", "configuracoes", "secundario", False,
             "Adicionar, ativar ou remover plataformas"),
            ("Importar página salva", "radar:importar", "importar", "secundario", radar.rodando,
             f"Lê as páginas .html salvas em {radar.pasta_importar}"),
            ("Abrir pasta", "radar:pasta", "pasta", "secundario", False, "Pasta onde salvar as páginas"),
        )
        x = area.x
        for rotulo, acao, icone_nome, variante, desab, dica in botoes:
            w = largura_botao(rotulo, icone_nome=icone_nome)
            if x + w > area.right and x > area.x:
                x, y = area.x, y + tokens.ALTURA_BOTAO + tokens.E2
            botao(sup, q, ctx.ui, pygame.Rect(x, y, w, tokens.ALTURA_BOTAO), rotulo, acao, variante=variante,
                  icone_nome=icone_nome, desabilitado=desab, tooltip=dica)
            x += w + tokens.E2
        return y + tokens.ALTURA_BOTAO + tokens.E3

    def _tabela(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, radar: ServicoRadar,
                rect: pygame.Rect) -> None:
        h = tokens.ALTURA_BOTAO
        metade = (rect.width - tokens.E2) // 2
        segmentado(sup, q, ctx.ui, pygame.Rect(rect.x, rect.y, metade, h), FILTRO_PERIODOS, self.periodo,
                   "radar:periodo")
        nome_plat = next((p.nome for p in radar.plataformas() if p.nome == self.plataforma), "Todas")
        botao(sup, q, ctx.ui, pygame.Rect(rect.x + metade + tokens.E2, rect.y, rect.width - metade - tokens.E2, h),
              f"Plataforma: {nome_plat}", "radar:plataforma", variante="secundario",
              tooltip="Clique para trocar a plataforma do filtro")
        y = rect.y + h + tokens.E2
        segmentado(sup, q, ctx.ui, pygame.Rect(rect.x, y, rect.width, h), FILTRO_CLASSES, self.classe, "radar:classe")
        y += h + tokens.E2
        busca_w = max(rect.width // 3, rect.width - 4 * largura_botao("Crescimento"))
        campo(sup, q, ctx.ui, pygame.Rect(rect.x, y, busca_w, altura_campo(True)), self.busca, ID_BUSCA,
              rotulo="Buscar produto", t=ctx.t)
        ordem_rect = pygame.Rect(rect.x + busca_w + tokens.E2, y + altura_campo(True) - h - tokens.E3,
                                 rect.right - rect.x - busca_w - tokens.E2, h)
        segmentado(sup, q, ctx.ui, ordem_rect, FILTRO_ORDENS, self.ordem, "radar:ordem")
        y += altura_campo(True)
        itens = self._ranking(radar)
        linhas = [ItemLista(i.produto, i.produto,
                            f"nota {i.nota.formatado(casas=0)} · 7 dias {i.volume_7d.formatado(casas=0)} · "
                            f"cresc. {i.crescimento.formatado(casas=0)} · {', '.join(i.plataformas)}",
                            i.classe, TOM_CLASSE.get(i.classe, "neutro")) for i in itens]
        lista(sup, q, ctx.ui, pygame.Rect(rect.x, y, rect.width, rect.bottom - y), linhas, self.sel, "radar:sel",
              "radar:lista", vazio="Nenhum produto no ranking",
              dica_vazio="Salve a lista de reclamações de uma plataforma e use Importar página salva.")

    def _plataformas(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, radar: ServicoRadar,
                     rect: pygame.Rect) -> None:
        interno = cartao(sup, q, rect, "Plataformas no Radar")
        y = interno.y
        coluna = (interno.width - 2 * tokens.E2 - largura_botao("Adicionar plataforma", icone_nome="mais")) // 2
        campo(sup, q, ctx.ui, pygame.Rect(interno.x, y, coluna, altura_campo(True)), self.nome, ID_NOME,
              rotulo="Nome da plataforma", t=ctx.t)
        campo(sup, q, ctx.ui, pygame.Rect(interno.x + coluna + tokens.E2, y, coluna, altura_campo(True)), self.slug,
              ID_SLUG, rotulo="Slug no Reclame Aqui", t=ctx.t)
        bx = interno.x + 2 * (coluna + tokens.E2)
        botao(sup, q, ctx.ui, pygame.Rect(bx, y + altura_campo(True) - tokens.ALTURA_BOTAO - tokens.E3,
                                          interno.right - bx, tokens.ALTURA_BOTAO),
              "Adicionar plataforma", "radar:adicionar", icone_nome="mais")
        y += altura_campo(True) + tokens.E2
        tema.texto(sup, q, "Slug novo entra desativado e não confirmado; a primeira leitura (ou importação) confirma.",
                   (interno.x, y), cor="texto_suave", tam=tokens.T_LEGENDA, largura_max=interno.width)
        y += tokens.T_LEGENDA + tokens.E3
        linha_h = tokens.ALTURA_BOTAO + tokens.E2
        for p in radar.plataformas():
            if y + linha_h > interno.bottom:
                break
            ativar = "Desativar" if p.ativo else "Ativar"
            w_rem = largura_botao(f"Remover {p.nome}")
            w_atv = largura_botao(f"{ativar} {p.nome}")
            info_w = interno.width - w_rem - w_atv - 2 * tokens.E2
            estado = ("ativa" if p.ativo else "inativa") + (" · confirmada" if p.confirmado else " · não confirmada")
            tema.texto(sup, q, f"{p.nome}  /empresa/{p.slug}/", (interno.x, y), negrito=True, largura_max=info_w)
            tema.texto(sup, q, f"{estado} · modo {p.modo}" + (f" — {p.motivo}" if p.motivo else ""),
                       (interno.x, y + tokens.T_CORPO + 2), cor="texto_suave", tam=tokens.T_LEGENDA,
                       largura_max=info_w)
            botao(sup, q, ctx.ui, pygame.Rect(interno.x + info_w + tokens.E2, y, w_atv, tokens.ALTURA_BOTAO),
                  f"{ativar} {p.nome}", "radar:alternar", p.chave, variante="secundario")
            botao(sup, q, ctx.ui, pygame.Rect(interno.right - w_rem, y, w_rem, tokens.ALTURA_BOTAO),
                  f"Remover {p.nome}", "radar:remover", p.chave, variante="perigo")
            y += linha_h + tokens.E2

    # ------------------------------------------------------------------ painel direito

    def tem_painel_direito(self, ctx: Contexto) -> bool:
        return ctx.servicos.radar is not None

    def desenhar_direito(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, area: pygame.Rect) -> None:
        radar: ServicoRadar = ctx.servicos.radar
        item = self._selecionado(radar)
        interno = painel(sup, q, area, item.produto if item else "Produto", borda_esquerda=True)
        y = interno.y
        if item is None:
            dica = pygame.Rect(interno.x, y, interno.width, interno.height // 2)
            estado_vazio(sup, q, dica, "Selecione um produto", "Volume por dia, categorias e ações aparecem aqui.")
            self._envios(sup, q, radar, pygame.Rect(interno.x, dica.bottom, interno.width,
                                                     interno.bottom - dica.bottom))
            return
        y = badge(sup, q, (interno.x, y), item.classe, TOM_CLASSE.get(item.classe, "neutro")).bottom + tokens.E2
        for rotulo, valor in (("Nota", item.nota.formatado(casas=0)), ("3 dias", item.volume_3d.formatado(casas=0)),
                              ("7 dias", item.volume_7d.formatado(casas=0)),
                              ("Crescimento", item.crescimento.formatado(casas=0)),
                              ("Graves", item.pct_graves.formatado(casas=0)),
                              ("Plataformas", ", ".join(item.plataformas) or "—")):
            tema.texto(sup, q, rotulo, (interno.x, y), cor="texto_suave", tam=tokens.T_LEGENDA)
            tema.texto(sup, q, valor, (interno.right, y), tam=tokens.T_LEGENDA, alinhar="dir",
                       largura_max=interno.width // 2 + tokens.E5)
            y += tokens.T_LEGENDA + tokens.E1
        y += tokens.E2
        y = self._barras(sup, q, item, interno, y)
        tema.texto(sup, q, "Categorias", (interno.x, y), negrito=True, tam=tokens.T_LEGENDA)
        y += tokens.T_LEGENDA + tokens.E1
        for categoria, n in sorted(item.categorias.items(), key=lambda kv: -kv[1])[:MAX_CATEGORIAS]:
            tema.texto(sup, q, f"{categoria}: {n}", (interno.x, y), cor="texto_suave", tam=tokens.T_LEGENDA,
                       largura_max=interno.width)
            y += tokens.T_LEGENDA + tokens.E1
        y += tokens.E2
        ignorado = item.produto in radar.ignorados
        for rotulo, acao, icone_nome, variante in (
            ("Analisar oferta", "radar:analisar", "play", "primario"),
            ("Abrir anúncios na Biblioteca", "radar:anuncios", "link", "secundario"),
            ("Abrir reclamações", "radar:reclamacoes", "link", "secundario"),
            ("Deixar de ignorar" if ignorado else "Ignorar", "radar:ignorar", "olho" if ignorado else "fechar",
             "secundario"),
        ):
            if y + tokens.ALTURA_BOTAO > interno.bottom:
                break
            botao(sup, q, ctx.ui, pygame.Rect(interno.x, y, interno.width, tokens.ALTURA_BOTAO), rotulo, acao,
                  item.produto, variante=variante, icone_nome=icone_nome)
            y += tokens.ALTURA_BOTAO + tokens.E2
        self._envios(sup, q, radar, pygame.Rect(interno.x, y, interno.width, interno.bottom - y))

    def _barras(self, sup: pygame.Surface, q: tema.Quadro, item: ItemRanking, interno: pygame.Rect, y: int) -> int:
        tema.texto(sup, q, "Reclamações por dia", (interno.x, y), negrito=True, tam=tokens.T_LEGENDA)
        y += tokens.T_LEGENDA + tokens.E1
        dias = sorted(item.por_dia.items())[-self.periodo:]
        if not dias:
            return y
        maximo = max(n for _, n in dias) or 1
        largura = min(BARRA_LARGURA_MAX, max(2, (interno.width - tokens.E1 * len(dias)) // len(dias)))
        for i, (dia, n) in enumerate(dias):
            altura = max(2, round(BARRAS_ALTURA * n / maximo))
            barra = pygame.Rect(interno.x + i * (largura + tokens.E1), y + BARRAS_ALTURA - altura, largura, altura)
            pygame.draw.rect(sup, tokens.COR["destaque"], barra, border_radius=2)
            q.tooltip(barra, f"{dia}: {n} reclamação(ões) [medido]")
        return y + BARRAS_ALTURA + tokens.E3

    def _envios(self, sup: pygame.Surface, q: tema.Quadro, radar: ServicoRadar, rect: pygame.Rect) -> None:
        if rect.height < LINHA * 2:
            return
        tema.texto(sup, q, "O que cada agente recebeu", (rect.x, rect.y), negrito=True, tam=tokens.T_LEGENDA)
        y = rect.y + tokens.T_LEGENDA + tokens.E1
        envios = radar.envios()
        if not envios:
            tema.texto(sup, q, "Nada enviado ainda.", (rect.x, y), cor="texto_suave", tam=tokens.T_LEGENDA)
            return
        for e in envios[:MAX_ENVIOS]:
            if y + tokens.T_LEGENDA > rect.bottom:
                break
            tema.texto(sup, q, f"{e.data[5:]} · {e.destinatario} · {e.produto} · {e.status}", (rect.x, y),
                       cor="texto_suave", tam=tokens.T_LEGENDA, largura_max=rect.width)
            y += tokens.T_LEGENDA + tokens.E1

    # ------------------------------------------------------------------ ações

    def acao(self, ctx: Contexto, nome: str, dado: Any) -> bool:
        radar: ServicoRadar | None = ctx.servicos.radar
        if radar is None:
            return False
        if nome == "atualizar":
            aviso = radar.atualizar_agora()
            ctx.avisar(aviso or "Radar lendo as plataformas…", "alerta" if aviso else "info")
        elif nome == "importar":
            aviso = radar.importar_paginas()
            ctx.avisar(aviso or "Importando páginas salvas…", "alerta" if aviso else "info")
        elif nome == "pausar":
            if radar.pausado:
                radar.retomar()
            else:
                radar.pausar()
        elif nome == "pasta":
            radar.pasta_importar.mkdir(parents=True, exist_ok=True)
            radar.abrir_link(radar.pasta_importar.as_uri())
        elif nome == "config":
            self.config_aberta = not self.config_aberta
        elif nome in ("periodo", "classe", "ordem"):
            setattr(self, nome, dado)
        elif nome == "plataforma":
            nomes = [TODAS, *sorted({p.nome for p in radar.plataformas()})]
            self.plataforma = nomes[(nomes.index(self.plataforma) + 1) % len(nomes)] if self.plataforma in nomes \
                else TODAS
        elif nome == "sel":
            self.sel.selecionado = str(dado)
        else:
            return self._acao_produto(ctx, radar, nome, dado) or self._acao_plataforma(ctx, radar, nome, dado)
        return True

    def _acao_produto(self, ctx: Contexto, radar: ServicoRadar, nome: str, dado: Any) -> bool:
        produto = str(dado)
        if nome == "analisar":
            erro = ctx.servicos.nsi.adicionar_radar({"produto": produto,
                                                     "link_anuncios": link_biblioteca_anuncios(produto)})
            ctx.avisar(erro or f"{produto} entrou na lista de ofertas.", "info" if erro else "sucesso")
            ctx.ir_para("ofertas")
        elif nome == "anuncios":
            radar.abrir_anuncios(produto)
        elif nome == "reclamacoes":
            radar.abrir_reclamacoes(produto)
        elif nome == "ignorar":
            if produto in radar.ignorados:
                radar.deixar_de_ignorar(produto)
                ctx.avisar(f"{produto} volta ao ranking.", "info")
            else:
                radar.ignorar(produto)
                self.sel.selecionado = None
                ctx.avisar(f"{produto} ignorado: não aparece no ranking nem é enviado aos agentes.", "info")
        else:
            return False
        return True

    def _acao_plataforma(self, ctx: Contexto, radar: ServicoRadar, nome: str, dado: Any) -> bool:
        if nome == "adicionar":
            erro = radar.adicionar_plataforma(self.nome.texto, self.slug.texto)
            if erro:
                self.slug.erro = erro
            else:
                ctx.avisar(f"{self.nome.texto.strip()} adicionada (desativada até você ativar).", "sucesso")
                self.nome.definir("")
                self.slug.definir("")
        elif nome == "alternar":
            radar.alternar_plataforma(str(dado))
        elif nome == "remover":
            plataforma = next((p for p in radar.plataformas() if p.chave == dado), None)
            if plataforma is not None:
                ctx.abrir_dialogo(Dialogo(f"Remover {plataforma.nome}?", "A plataforma sai do Radar. As "
                                          "reclamações já lidas continuam no histórico.", "radar:remover_ok",
                                          plataforma.chave, rotulo_confirmar="Remover", perigo=True))
        elif nome == "remover_ok":
            radar.remover_plataforma(str(dado))
            ctx.avisar("Plataforma removida.", "sucesso")
        else:
            return False
        return True

    def rolar(self, ctx: Contexto, ident: str, passos: int) -> bool:
        if ident != "radar:lista":
            return False
        self.sel.rolar(passos)
        return True

    def campos(self) -> dict[str, EstadoCampo]:
        return {ID_BUSCA: self.busca, ID_NOME: self.nome, ID_SLUG: self.slug}
