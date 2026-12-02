"""Tela Análise de Ofertas: link manual, observações, nível, stepper, cartões e lista de ofertas.

O dono cola o link (sozinho ou no meio de um texto), os agentes trabalham e
a tela mostra cada etapa. Toda falha chega como estado (erro/cancelado) ou
aviso; a tela nunca chama rede: tudo passa por ``ServicoNSI``.
"""

from __future__ import annotations

import time
from typing import Any

import pygame

from ...orquestrador.nsi_pipeline import AGENTE_POR_ETAPA
from ...servicos.nsi import (
    ETAPAS_STEPPER,
    FASE_CANCELADO,
    FASE_CARREGANDO,
    FASE_ERRO,
    FASE_SUCESSO,
    FASE_VAZIO,
    NIVEL_PADRAO,
    TOM_ETIQUETA,
    TOM_VEREDITO,
    CartaoResultado,
    LinhaCartao,
    resumo_texto,
    validar_url,
)
from .. import tema, tokens
from ..componentes import (
    Dialogo,
    EstadoCampo,
    EstadoLista,
    Etapa,
    ItemLista,
    altura_campo,
    altura_stepper,
    badge,
    botao,
    campo,
    cartao,
    estado_vazio,
    largura_badge,
    largura_botao,
    lista,
    painel,
    segmentado,
    stepper,
)
from ..componentes.base import cor_tom
from ..componentes.campo import ALTURA_ROTULO
from ..componentes.cartao import ALTURA_TITULO
from .base import Contexto, TelaBase, cabecalho

ID_URL = "ofertas:url"
ID_OBS = "ofertas:obs"
COLUNA_ESQ_W = 320
COLUNA_ESQ_W_LARGA = 360
LARGURA_COLUNA_LARGA = 1100
CARTAO_LARGURA_MIN = 380
MAX_LINHAS_VALOR = 2
ROTULO_MAX_W = 140
LINHA_CARTAO_H = 22
PASSO_ROLAGEM = 60
NIVEIS = [(1, "1"), (2, "2"), (3, "3")]
NIVEL_W = 120
INBOX_ALTURA_MIN = 220
VEREDITO_EXTRA_H = 36
BARRA_PROGRESSO_H = 6
LARGURA_PROGRESSO = 360
ABA_ETAPAS = "etapas"
ABA_LISTA = "lista"
DICA_URL = "Pode colar uma frase inteira: o link é encontrado no meio do texto."
DICA_OBS = "Ex.: vi 40 anúncios ativos, no ar há 12 dias. Vira dado informado pelo dono."
TOOLTIP_GERAR = "Disponível quando o veredito é VALE TESTAR ou TESTAR COM CAUTELA"


class TelaOfertas(TelaBase):
    ident = "ofertas"
    titulo = "Análise de Ofertas"
    icone = "ofertas"

    def __init__(self) -> None:
        self.url = EstadoCampo(placeholder="https://exemplo.com/oferta", dica=DICA_URL)
        self.obs = EstadoCampo(placeholder="Observações (opcional)", dica=DICA_OBS, max_len=500)
        self.nivel = NIVEL_PADRAO
        self.aba = ABA_ETAPAS
        self.inbox_sel = EstadoLista()
        self.rolagem = 0
        self._altura_resultado = 0
        self._altura_visivel = 0
        self._texto_validado = ""
        self._inicio: float | None = None

    # ------------------------------------------------------------------ estado

    def atualizar(self, ctx: Contexto, dt: float) -> None:
        """Validação inline enquanto o dono digita (vazio só reclama ao tentar analisar)."""
        if self.url.texto != self._texto_validado:
            self._texto_validado = self.url.texto
            self.url.erro = validar_url(self.url.texto) if self.url.texto.strip() else None
        rodando = ctx.servicos.nsi.rodando
        if rodando and self._inicio is None:
            self._inicio = time.monotonic()
        elif not rodando:
            self._inicio = None

    def campos(self) -> dict[str, EstadoCampo]:
        return {ID_URL: self.url, ID_OBS: self.obs}

    # ------------------------------------------------------------------ desenho

    def desenhar(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, area: pygame.Rect) -> None:
        y = cabecalho(sup, q, area, "Análise de Ofertas",
                      "Cole o link, escolha o nível e analise. Todo número mostra de onde veio.")
        y = self._entrada(sup, q, ctx, pygame.Rect(area.x, y, area.width, 0))
        corpo = pygame.Rect(area.x, y + tokens.E3, area.width, area.bottom - y - tokens.E3)
        largura_esq = COLUNA_ESQ_W_LARGA if corpo.width >= LARGURA_COLUNA_LARGA else COLUNA_ESQ_W
        esquerda = pygame.Rect(corpo.x, corpo.y, min(largura_esq, corpo.width // 2), corpo.height)
        direita = pygame.Rect(esquerda.right + tokens.E4, corpo.y, corpo.right - esquerda.right - tokens.E4,
                              corpo.height)
        self._coluna_esquerda(sup, q, ctx, esquerda)
        self._resultado(sup, q, ctx, direita)

    def _entrada(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, rect: pygame.Rect) -> int:
        """Link grande + Colar; abaixo, observações, nível, Analisar e Cancelar. Devolve o y final."""
        nsi = ctx.servicos.nsi
        rodando = nsi.rodando
        bh = tokens.ALTURA_BOTAO
        w_colar = largura_botao("Colar", icone_nome="colar")
        alto = altura_campo(True)
        campo(sup, q, ctx.ui, pygame.Rect(rect.x, rect.y, rect.width - w_colar - tokens.E2, alto), self.url, ID_URL,
              rotulo="Cole aqui o link da oferta", desabilitado=rodando, t=ctx.t)
        botao(sup, q, ctx.ui, pygame.Rect(rect.right - w_colar, rect.y + ALTURA_ROTULO, w_colar, bh), "Colar",
              "ofertas:colar", icone_nome="colar", desabilitado=rodando,
              tooltip="Cola o link da área de transferência (Ctrl+V)")
        y = rect.y + alto + tokens.E1
        w_analisar = largura_botao("Analisar oferta", icone_nome="play")
        w_cancelar = largura_botao("Cancelar", icone_nome="fechar")
        f = tema.fonte(tokens.T_CORPO)
        rotulo_nivel_w = f.size("Nível")[0] + tokens.E2
        controles_w = rotulo_nivel_w + NIVEL_W + w_analisar + w_cancelar + 4 * tokens.E2
        obs_w = rect.width - controles_w
        campo(sup, q, ctx.ui, pygame.Rect(rect.x, y, obs_w, altura_campo(False)), self.obs, ID_OBS,
              desabilitado=rodando, t=ctx.t)
        x = rect.x + obs_w + tokens.E3
        tema.texto(sup, q, "Nível", (x, y + (bh - f.get_height()) // 2), cor="texto_suave")
        x += rotulo_nivel_w
        segmentado(sup, q, ctx.ui, pygame.Rect(x, y, NIVEL_W, bh), NIVEIS, self.nivel, "ofertas:nivel",
                   desabilitado=rodando)
        q.tooltip(pygame.Rect(x, y, NIVEL_W, bh), "1 = ficha rápida · 2 = + estimativas e orçamento · "
                                                  "3 = + risco, veredito e plano")
        x += NIVEL_W + tokens.E2
        botao(sup, q, ctx.ui, pygame.Rect(x, y, w_analisar, bh), "Analisar oferta", "ofertas:analisar",
              variante="primario", icone_nome="play", desabilitado=rodando)
        x += w_analisar + tokens.E2
        botao(sup, q, ctx.ui, pygame.Rect(x, y, w_cancelar, bh), "Cancelar", "ofertas:cancelar", variante="perigo",
              icone_nome="fechar", desabilitado=not rodando or nsi.estado.cancelando)
        return y + altura_campo(False)

    def _coluna_esquerda(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, rect: pygame.Rect) -> None:
        nsi = ctx.servicos.nsi
        etapas = [Etapa(self._nome_etapa(ctx, e.nome), e.status, e.mensagem) for e in nsi.estado.etapas]
        if not etapas:
            etapas = [Etapa(self._nome_etapa(ctx, rotulo), "pendente", "") for rotulo, _ in ETAPAS_STEPPER]
        altura_etapas = altura_stepper(len(etapas)) + 2 * tokens.E3 + ALTURA_TITULO
        if altura_etapas + tokens.E3 + INBOX_ALTURA_MIN <= rect.height:
            etapas_rect = pygame.Rect(rect.x, rect.y, rect.width, altura_etapas)
            self._etapas(sup, q, ctx, etapas_rect, etapas, "Etapas")
            self._inbox(sup, q, ctx, pygame.Rect(rect.x, etapas_rect.bottom + tokens.E3, rect.width,
                                                 rect.bottom - etapas_rect.bottom - tokens.E3))
            return
        # Janela baixa: Etapas e Lista dividem o espaço em abas (a análise rodando mostra as etapas).
        aba = ABA_ETAPAS if nsi.rodando else self.aba
        abas = [(ABA_ETAPAS, "Etapas"), (ABA_LISTA, f"Lista ({len(nsi.inbox)})")]
        segmentado(sup, q, ctx.ui, pygame.Rect(rect.x, rect.y, rect.width, tokens.ALTURA_BOTAO), abas, aba,
                   "ofertas:aba", desabilitado=nsi.rodando)
        resto = pygame.Rect(rect.x, rect.y + tokens.ALTURA_BOTAO + tokens.E2, rect.width,
                            rect.height - tokens.ALTURA_BOTAO - tokens.E2)
        if aba == ABA_ETAPAS:
            self._etapas(sup, q, ctx, resto, etapas, "Etapas da análise")
        else:
            self._inbox(sup, q, ctx, resto)

    def _etapas(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, rect: pygame.Rect, etapas: list[Etapa],
                titulo: str) -> None:
        interno = cartao(sup, q, rect, titulo)
        anterior = sup.get_clip()
        sup.set_clip(interno.clip(anterior) if anterior else interno)
        cabe = altura_stepper(len(etapas)) <= interno.height
        stepper(sup, q if cabe else None, interno, etapas, ctx.t)
        sup.set_clip(anterior)

    @staticmethod
    def _nome_etapa(ctx: Contexto, rotulo: str) -> str:
        """"Coletor · Funil": a etapa e o agente do escritório que faz o trabalho."""
        internas = next((i for r, i in ETAPAS_STEPPER if r == rotulo), ())
        agente_id = AGENTE_POR_ETAPA.get(internas[0]) if internas else None
        agente = ctx.servicos.agentes.agente(agente_id) if agente_id else None
        return f"{rotulo} · {agente.get('name', agente_id)}" if agente else rotulo

    def _inbox(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, rect: pygame.Rect) -> None:
        nsi = ctx.servicos.nsi
        titulo = f"Lista de ofertas ({len(nsi.inbox)})" + (f" · {len(nsi.fila)} na fila" if nsi.fila else "")
        interno = cartao(sup, q, rect, titulo)
        bh = tokens.ALTURA_BOTAO
        meia = (interno.width - tokens.E2) // 2
        sel = self.inbox_sel.selecionado
        do_radar = nsi.item_radar(sel) is not None if sel else False
        botoes = (
            ("Adicionar link", "ofertas:inbox_adicionar", "mais", False, "Adiciona o link do campo à lista"),
            ("Remover", "ofertas:inbox_remover", "lixeira", sel is None, None),
            ("Abrir anúncios", "ofertas:inbox_analisar", "link", False,
             "Sugestão do Radar: abre a Biblioteca de Anúncios para você escolher a oferta e colar o link aqui")
            if do_radar else
            ("Analisar", "ofertas:inbox_analisar", "play", sel is None or nsi.rodando, "Analisa a oferta selecionada"),
            ("Analisar todas", "ofertas:inbox_todas", "play", not nsi.inbox or nsi.rodando,
             "Analisa a lista inteira, uma por vez"),
        )
        for i, (rotulo, acao, icone_nome, desab, dica) in enumerate(botoes):
            linha, coluna = divmod(i, 2)
            r = pygame.Rect(interno.x + coluna * (meia + tokens.E2), interno.y + linha * (bh + tokens.E2), meia, bh)
            botao(sup, q, ctx.ui, r, rotulo, acao, icone_nome=icone_nome, desabilitado=desab, tooltip=dica)
        topo_lista = interno.y + 2 * (bh + tokens.E2)
        lista_rect = pygame.Rect(interno.x, topo_lista, interno.width, interno.bottom - topo_lista)
        itens = [ItemLista(i.url, f"{i.produto} (Radar)" if i.produto else i.url.split("//", 1)[-1],
                           badge_texto=i.status, badge_tom=i.tom) for i in nsi.inbox]
        lista(sup, q, ctx.ui, lista_rect, itens, self.inbox_sel, "ofertas:inbox_sel", "ofertas:inbox",
              vazio="Lista vazia", dica_vazio="Adicione links para analisar depois (também lê dados/ofertas_inbox.txt).")

    def _resultado(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, rect: pygame.Rect) -> None:
        nsi = ctx.servicos.nsi
        fase = nsi.estado.fase
        if fase == FASE_SUCESSO:
            acoes = pygame.Rect(rect.x, rect.y, rect.width, tokens.ALTURA_BOTAO)
            self._acoes_resultado(sup, q, ctx, acoes)
            area = pygame.Rect(rect.x, acoes.bottom + tokens.E3, rect.width, rect.bottom - acoes.bottom - tokens.E3)
            self._cartoes(sup, q, area, nsi.cartoes())
            return
        pygame.draw.rect(sup, tokens.COR["painel"], rect, border_radius=tokens.RAIO_G)
        if fase == FASE_VAZIO:
            estado_vazio(sup, q, rect, "Nenhuma análise ainda",
                         "Cole um link acima e clique em Analisar oferta. Os agentes trabalham no Escritório "
                         "enquanto a análise roda.")
        elif fase == FASE_CARREGANDO:
            self._carregando(sup, q, ctx, rect)
        elif fase in (FASE_ERRO, FASE_CANCELADO):
            titulo = "A análise não pôde terminar" if fase == FASE_ERRO else "Análise cancelada"
            dica = nsi.estado.erro if fase == FASE_ERRO else "Nada foi alterado. Você pode analisar de novo."
            estado_vazio(sup, q, rect, titulo, dica)
            y = rect.centery + 3 * tokens.E5
            w = largura_botao("Tentar de novo", icone_nome="atualizar")
            w2 = largura_botao("Nova análise")
            x = rect.centerx - (w + w2 + tokens.E2) // 2
            botao(sup, q, ctx.ui, pygame.Rect(x, y, w, tokens.ALTURA_BOTAO), "Tentar de novo", "ofertas:repetir",
                  variante="primario", icone_nome="atualizar")
            botao(sup, q, ctx.ui, pygame.Rect(x + w + tokens.E2, y, w2, tokens.ALTURA_BOTAO), "Nova análise",
                  "ofertas:nova")

    def _carregando(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, rect: pygame.Rect) -> None:
        nsi = ctx.servicos.nsi
        etapas = nsi.estado.etapas
        feitas = sum(1 for e in etapas if e.status in ("ok", "erro"))
        atual = nsi.rotulo_etapa_atual()
        agente = ctx.servicos.agentes.agente(nsi.agente_ativo()) if nsi.agente_ativo() else None
        if nsi.estado.cancelando:
            titulo, dica = "Cancelando…", "Esperando a etapa atual parar com segurança."
        elif atual:
            quem = f"{agente.get('name')} está trabalhando nisso no Escritório." if agente else ""
            titulo, dica = f"Rodando: {atual}", quem
        else:
            titulo, dica = "Preparando a análise…", ""
        segundos = int(time.monotonic() - self._inicio) if self._inicio is not None else 0
        estado_vazio(sup, q, rect, titulo, f"{dica} {nsi.estado.url} · {segundos} s".strip())
        largura = min(LARGURA_PROGRESSO, rect.width - 2 * tokens.E5)
        barra = pygame.Rect(rect.centerx - largura // 2, rect.centery + 3 * tokens.E5, largura, BARRA_PROGRESSO_H)
        tema.barra(sup, barra, feitas, max(1, len(etapas)))
        tema.texto(sup, q, f"{feitas} de {len(etapas)} etapas", (rect.centerx, barra.bottom + tokens.E2),
                   cor="texto_suave", tam=tokens.T_LEGENDA, alinhar="centro")

    def _acoes_resultado(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, rect: pygame.Rect) -> None:
        nsi = ctx.servicos.nsi
        material = nsi.estado.material_status
        botoes = [
            ("Abrir relatório completo", "Relatório", "ofertas:abrir_relatorio", "relatorios",
             nsi.estado.relatorio is None, "primario", "Abre o relatório na tela Relatórios"),
            ("Copiar resumo", "Copiar", "ofertas:copiar", "copiar", False, "secundario", None),
            ("Salvar na lista", "Salvar", "ofertas:salvar_lista", "mais", False, "secundario", None),
            ("Gerar material original", "Material", "ofertas:gerar", "check", not nsi.pode_gerar_material(),
             "secundario", f"Material: {material}" if material else TOOLTIP_GERAR),
            ("Nova análise", "Nova", "ofertas:nova", None, False, "fantasma", "Nova análise (Ctrl+N)"),
        ]
        espacos = tokens.E2 * (len(botoes) - 1)
        compacto = sum(largura_botao(b[0], icone_nome=b[3]) for b in botoes) + espacos > rect.width
        x = rect.x
        for nome, curto, acao, icone_nome, desab, variante, dica in botoes:
            rotulo = curto if compacto else nome
            w = largura_botao(rotulo, icone_nome=icone_nome)
            if compacto:
                w = (rect.width - espacos) // len(botoes)
            botao(sup, q, ctx.ui, pygame.Rect(x, rect.y, w, rect.height), rotulo, acao, variante=variante,
                  icone_nome=icone_nome, desabilitado=desab, tooltip=dica, nome=nome)
            x += w + tokens.E2

    # ------------------------------------------------------------------ cartões

    def _cartoes(self, sup: pygame.Surface, q: tema.Quadro, area: pygame.Rect, cartoes: list[CartaoResultado]) -> None:
        q.rolavel(area, "ofertas:resultado")
        colunas = max(1, (area.width + tokens.E3) // (CARTAO_LARGURA_MIN + tokens.E3))
        largura = (area.width - tokens.E3 * (colunas - 1)) // colunas
        interno_w = largura - 2 * tokens.E4
        topo = [area.y] * colunas
        posicoes: list[pygame.Rect] = []
        for c in cartoes:
            altura = self._altura_cartao(c, interno_w)
            coluna = topo.index(min(topo))
            posicoes.append(pygame.Rect(area.x + coluna * (largura + tokens.E3), topo[coluna], largura, altura))
            topo[coluna] += altura + tokens.E3
        self._altura_resultado = max(topo) - area.y
        self._altura_visivel = area.height
        self.rolagem = max(0, min(self.rolagem, max(0, self._altura_resultado - area.height)))
        anterior = sup.get_clip()
        sup.set_clip(area.clip(anterior) if anterior else area)
        for dados, rect in zip(cartoes, posicoes, strict=True):
            r = rect.move(0, -self.rolagem)
            if r.bottom < area.y or r.y > area.bottom:
                continue
            self._um_cartao(sup, q if area.contains(r) else None, r, dados)
        sup.set_clip(anterior)

    @staticmethod
    def _largura_rotulo(largura: int) -> int:
        return min(largura * 2 // 5, ROTULO_MAX_W)

    @classmethod
    def _largura_valor(cls, linha: LinhaCartao, largura: int) -> int:
        etiqueta = largura_badge(linha.etiqueta) + tokens.E2 if linha.etiqueta else 0
        return max(10, largura - cls._largura_rotulo(largura) - tokens.E2 - etiqueta - tokens.E1)

    @classmethod
    def _linhas_texto(cls, linha: LinhaCartao, largura: int) -> list[str]:
        """Linha sem rótulo (justificativa, limitação) quebra livre; com rótulo, o valor usa até 2 linhas."""
        f = tema.fonte(tokens.T_CORPO)
        if not linha.rotulo:
            return tema.quebrar_linhas(f, linha.valor, largura)
        partes = tema.quebrar_linhas(f, linha.valor, cls._largura_valor(linha, largura))
        if len(partes) > MAX_LINHAS_VALOR:
            partes = [*partes[:MAX_LINHAS_VALOR - 1], " ".join(partes[MAX_LINHAS_VALOR - 1:])]
        return partes or [""]

    def _altura_cartao(self, c: CartaoResultado, largura: int) -> int:
        linhas = [x for x in c.linhas if x.rotulo not in ("Classe", "Nota")] if c.titulo == "Veredito" else c.linhas
        total = sum(len(self._linhas_texto(linha, largura)) for linha in linhas)
        extra = VEREDITO_EXTRA_H if c.titulo == "Veredito" else 0
        return 2 * tokens.E3 + ALTURA_TITULO + max(1, total) * LINHA_CARTAO_H + extra

    def _um_cartao(self, sup: pygame.Surface, q: tema.Quadro | None, rect: pygame.Rect, c: CartaoResultado) -> None:
        classe = next((linha.valor for linha in c.linhas if linha.rotulo == "Classe"), "")
        faixa = cor_tom(TOM_VEREDITO.get(classe, "neutro")) if c.titulo == "Veredito" else None
        interno = cartao(sup, q, rect, c.titulo, faixa=faixa)
        y = interno.y
        linhas = c.linhas
        if c.titulo == "Veredito":
            nota = next((linha for linha in c.linhas if linha.rotulo == "Nota"), None)
            b = badge(sup, q, (interno.x, y), classe or "SEM VEREDITO", TOM_VEREDITO.get(classe, "neutro"), solido=True)
            if nota is not None:
                limite = interno.right
                if nota.etiqueta:
                    badge(sup, q, (interno.right, y), nota.etiqueta, TOM_ETIQUETA.get(nota.etiqueta, "neutro"),
                          alinhar_dir=True)
                    limite -= largura_badge(nota.etiqueta) + tokens.E2
                tema.texto(sup, q, nota.valor, (b.right + tokens.E3, y), tam=tokens.T_SUB, negrito=True,
                           largura_max=max(10, limite - b.right - tokens.E3))
            y += VEREDITO_EXTRA_H
            linhas = [linha for linha in c.linhas if linha.rotulo not in ("Classe", "Nota")]
        for linha in linhas:
            partes = self._linhas_texto(linha, interno.width)
            if linha.rotulo:
                self._linha(sup, q, pygame.Rect(interno.x, y, interno.width, LINHA_CARTAO_H), linha, partes)
            else:
                for parte in partes:
                    tema.texto(sup, q, parte, (interno.x, y + 1), cor="texto_suave", largura_max=interno.width)
            y += LINHA_CARTAO_H * len(partes)

    def _linha(self, sup: pygame.Surface, q: tema.Quadro | None, rect: pygame.Rect, linha: LinhaCartao,
               partes: list[str]) -> None:
        if linha.etiqueta:
            badge(sup, q, (rect.right, rect.y), linha.etiqueta, TOM_ETIQUETA.get(linha.etiqueta, "neutro"),
                  alinhar_dir=True)
        w_rot = self._largura_rotulo(rect.width)
        tema.texto(sup, q, linha.rotulo, (rect.x, rect.y + 2), cor="texto_suave", tam=tokens.T_LEGENDA,
                   largura_max=w_rot)
        x = rect.x + w_rot + tokens.E2
        largura = self._largura_valor(linha, rect.width)
        for i, parte in enumerate(partes):
            tema.texto(sup, q, parte, (x, rect.y + 1 + i * LINHA_CARTAO_H), largura_max=largura)

    # ------------------------------------------------------------------ painel direito

    def tem_painel_direito(self, ctx: Contexto) -> bool:
        return True

    def desenhar_direito(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, area: pygame.Rect) -> None:
        nsi = ctx.servicos.nsi
        interno = painel(sup, q, area, "Análise atual", borda_esquerda=True)
        est = nsi.estado
        estados = {FASE_VAZIO: "sem análise", FASE_CARREGANDO: "rodando", FASE_SUCESSO: "concluída",
                   FASE_ERRO: "não terminou", FASE_CANCELADO: "cancelada"}
        linhas: list[tuple[str, str]] = [("Estado", estados[est.fase]), ("Link", est.url or "—"),
                                         ("Nível", str(est.nivel))]
        agente = nsi.agente_ativo()
        if agente:
            dados = ctx.servicos.agentes.agente(agente) or {}
            linhas.append(("Trabalhando agora", f"{dados.get('name', agente)} · {nsi.rotulo_etapa_atual()}"))
        if est.resultado is not None and est.resultado.veredito is not None:
            linhas.append(("Veredito", f"{est.resultado.veredito.classe} · nota {est.resultado.veredito.nota}/100"))
        if est.relatorio is not None:
            linhas.append(("Relatório", est.relatorio.caminho_md.name))
        if est.material_status:
            linhas.append(("Material original", est.material_status))
        if nsi.fila:
            linhas.append(("Na fila", str(len(nsi.fila))))
        y = interno.y
        f = tema.fonte(tokens.T_CORPO)
        for rotulo, valor in linhas:
            tema.texto(sup, q, rotulo, (interno.x, y), cor="texto_suave", tam=tokens.T_LEGENDA)
            y += tokens.T_LEGENDA + tokens.E1
            for parte in tema.quebrar_linhas(f, valor, interno.width)[:2]:
                tema.texto(sup, q, parte, (interno.x, y), largura_max=interno.width)
                y += f.get_linesize()
            y += tokens.E3
        rodape = ("Ctrl+N nova análise", "Ctrl+V cola o link", "Enter analisa")
        fy = interno.bottom - len(rodape) * (tokens.T_LEGENDA + tokens.E1)
        for texto in rodape:
            tema.texto(sup, q, texto, (interno.x, fy), cor="texto_suave", tam=tokens.T_LEGENDA,
                       largura_max=interno.width)
            fy += tokens.T_LEGENDA + tokens.E1

    # ------------------------------------------------------------------ ações

    def acao(self, ctx: Contexto, nome: str, dado: Any) -> bool:
        nsi = ctx.servicos.nsi
        if nome == "nivel":
            self.nivel = int(dado)
        elif nome == "aba":
            self.aba = str(dado)
        elif nome == "colar":
            self.colar(ctx)
        elif nome == "analisar":
            self.analisar(ctx)
        elif nome == "repetir":
            self.url.definir(nsi.estado.url)
            self.analisar(ctx)
        elif nome == "cancelar":
            nsi.cancelar()
        elif nome == "nova":
            self.nova(ctx)
        elif nome == "copiar":
            ok = ctx.copiar(resumo_texto(nsi.estado))
            ctx.avisar("Resumo copiado." if ok else "Não consegui copiar o resumo.", "sucesso" if ok else "alerta")
        elif nome == "salvar_lista":
            erro = nsi.adicionar_inbox(nsi.estado.url)
            ctx.avisar(erro or "Oferta salva na lista.", "alerta" if erro else "sucesso")
        elif nome == "abrir_relatorio" and nsi.estado.relatorio is not None:
            ctx.servicos.relatorio_selecionado = nsi.estado.relatorio.caminho_md
            ctx.ir_para("relatorios")
        elif nome == "gerar":
            self._confirmar_material(ctx)
        elif nome == "gerar_confirmado":
            if nsi.gerar_material(ctx.servicos.gerador_material()):
                ctx.avisar("Gerando material original com o LLM local…", "info")
        else:
            return self._acao_inbox(ctx, nome, dado)
        return True

    def _acao_inbox(self, ctx: Contexto, nome: str, dado: Any) -> bool:
        nsi = ctx.servicos.nsi
        if nome == "inbox_sel":
            self.inbox_sel.selecionado = str(dado)
        elif nome == "inbox_adicionar":
            erro = nsi.adicionar_inbox(self.url.texto)
            if erro:
                self.url.erro = erro
            else:
                ctx.avisar("Link adicionado à lista.", "sucesso")
        elif nome == "inbox_remover" and self.inbox_sel.selecionado:
            nsi.remover_inbox(self.inbox_sel.selecionado)
            self.inbox_sel.selecionado = None
        elif nome == "inbox_analisar" and self.inbox_sel.selecionado and nsi.abrir_sugestao(self.inbox_sel.selecionado):
            ctx.avisar("Anúncios abertos no navegador. Escolha a oferta e cole o link da página aqui.", "info")
        elif nome == "inbox_analisar" and self.inbox_sel.selecionado:
            self.url.definir(self.inbox_sel.selecionado)
            self.analisar(ctx)
        elif nome == "inbox_todas":
            quantidade = nsi.analisar_todas(self.nivel)
            ctx.avisar(f"{quantidade} ofertas na fila de análise.", "info")
        else:
            return False
        return True

    def _confirmar_material(self, ctx: Contexto) -> None:
        nsi = ctx.servicos.nsi
        if not nsi.pode_gerar_material():
            return
        if not ctx.servicos.config.perguntar_antes_de_gerar():
            self.acao(ctx, "gerar_confirmado", None)
            return
        ctx.abrir_dialogo(Dialogo(
            "Gerar material original?",
            "O agente vai escrever gancho, roteiro, CTA e legenda ORIGINAIS com o LLM local, a partir dos fatos "
            "desta oferta e do plano do Estrategista. Nada de texto, imagem ou marca de terceiros entra no material.",
            "ofertas:gerar_confirmado", rotulo_confirmar="Gerar material",
        ))

    def analisar(self, ctx: Contexto) -> None:
        self.url.erro = validar_url(self.url.texto)
        if self.url.erro:
            ctx.focar(ID_URL)
            return
        erro = ctx.servicos.nsi.iniciar(self.url.texto, self.nivel, self.obs.texto)
        if erro:
            self.url.erro = erro
            return
        self.rolagem = 0
        ctx.focar(None)

    def colar(self, ctx: Contexto) -> None:
        texto = ctx.colar().strip()
        if not texto:
            ctx.avisar("A área de transferência está vazia.", "alerta")
            return
        self.url.definir(texto)
        self.url.erro = validar_url(texto)

    def nova(self, ctx: Contexto) -> None:
        ctx.servicos.nsi.nova_analise()
        self.url.definir("")
        self.obs.definir("")
        self.rolagem = 0
        ctx.focar(ID_URL)

    def tecla(self, ctx: Contexto, evento: pygame.event.Event) -> bool:
        if evento.type == pygame.KEYDOWN and evento.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            if not ctx.servicos.nsi.rodando:
                self.analisar(ctx)
            return True
        return False

    def rolar(self, ctx: Contexto, ident: str, passos: int) -> bool:
        if ident == "ofertas:resultado":
            self.rolagem = max(0, min(max(0, self._altura_resultado - self._altura_visivel),
                                      self.rolagem - passos * PASSO_ROLAGEM))
            return True
        if ident == "ofertas:inbox":
            self.inbox_sel.rolar(passos)
            return True
        return False
