"""Tela Configurações: interruptores, escolhas e campos validados, Salvar e Restaurar padrão.

Os valores vêm de ``ServicoConfiguracoes`` (YAML editado linha a linha). A
validação é inline enquanto o dono digita; nada é gravado antes de Salvar.
"""

from __future__ import annotations

from typing import Any

import pygame

from ...servicos.configuracoes import CampoConfig, ServicoConfiguracoes
from .. import tema, tokens
from ..componentes import (
    Dialogo,
    EstadoCampo,
    botao,
    campo,
    cartao,
    interruptor,
    largura_botao,
    segmentado,
)
from ..componentes.cartao import ALTURA_TITULO
from ..componentes.segmentado import LARGURA_INTERRUPTOR
from .base import Contexto, TelaBase, cabecalho

PREFIXO_CAMPO = "configuracoes:campo:"
LINHA_SIMPLES_H = 36
LINHA_CAMPO_H = 56
ROTULO_W = 220
CONTROLE_W_MAX = 280
CARTAO_LARGURA_MIN = 460
PASSO_ROLAGEM = 60
AJUDA_H = 16


def _altura_linha(c: CampoConfig) -> int:
    base = LINHA_SIMPLES_H if c.tipo in ("booleano", "escolha") else LINHA_CAMPO_H
    return base + (AJUDA_H if c.ajuda and c.tipo in ("booleano", "escolha") else 0)


class TelaConfiguracoes(TelaBase):
    ident = "configuracoes"
    titulo = "Configurações"
    icone = "configuracoes"

    def __init__(self) -> None:
        self.textos: dict[str, EstadoCampo] = {}
        self._enviado: dict[str, str] = {}
        self.rolagem = 0
        self._altura = 0
        self._visivel = 0

    # ------------------------------------------------------------------ estado dos campos

    def _servico(self, ctx: Contexto) -> ServicoConfiguracoes:
        return ctx.servicos.config  # type: ignore[no-any-return]

    def _sincronizar(self, ctx: Contexto, forcar: bool = False) -> None:
        servico = self._servico(ctx)
        for c in servico.campos():
            if c.tipo in ("booleano", "escolha"):
                continue
            ident = PREFIXO_CAMPO + c.ident
            if ident not in self.textos or forcar:
                texto = c.exibir(servico.valor(c.ident))
                estado = self.textos.setdefault(ident, EstadoCampo(max_len=200))
                estado.definir(texto)
                self._enviado[ident] = texto

    def atualizar(self, ctx: Contexto, dt: float) -> None:
        """Valida inline: cada mudança de texto vai ao serviço, que devolve o erro."""
        self._sincronizar(ctx)
        servico = self._servico(ctx)
        for ident, estado in self.textos.items():
            if self._enviado.get(ident) == estado.texto:
                continue
            self._enviado[ident] = estado.texto
            estado.erro = servico.definir(ident.removeprefix(PREFIXO_CAMPO), estado.texto)

    def campos(self) -> dict[str, EstadoCampo]:
        return self.textos

    def com_erro(self) -> list[str]:
        return [ident for ident, estado in self.textos.items() if estado.erro]

    # ------------------------------------------------------------------ desenho

    def desenhar(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, area: pygame.Rect) -> None:
        self._sincronizar(ctx)
        servico = self._servico(ctx)
        y = cabecalho(sup, q, area, "Configurações",
                      "Cada valor é gravado na própria linha do YAML; os comentários ficam intactos.")
        y = self._barra(sup, q, ctx, pygame.Rect(area.x, y, area.width, tokens.ALTURA_BOTAO), servico)
        if servico.erros_leitura:
            aviso = pygame.Rect(area.x, y, area.width, tokens.ALTURA_BOTAO)
            pygame.draw.rect(sup, tokens.misturar(tokens.COR["painel"], tokens.COR["alerta"], 0.18), aviso,
                             border_radius=tokens.RAIO_P)
            tema.texto(sup, q, "Arquivo ilegível, usando padrões: " + servico.erros_leitura[0],
                       (aviso.x + tokens.E3, aviso.y + tokens.E2), cor="alerta", largura_max=aviso.width - tokens.E4)
            y = aviso.bottom + tokens.E3
        self._grupos(sup, q, ctx, pygame.Rect(area.x, y, area.width, area.bottom - y), servico)

    def _barra(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, rect: pygame.Rect,
               servico: ServicoConfiguracoes) -> int:
        pendente = servico.pendente() or bool(self.com_erro())
        x = rect.x
        for rotulo, acao, icone_nome, variante, desab in (
            ("Salvar", "configuracoes:salvar", "check", "primario", not pendente),
            ("Descartar", "configuracoes:descartar", "fechar", "secundario", not pendente),
            ("Restaurar padrão", "configuracoes:restaurar", "atualizar", "perigo", False),
        ):
            w = largura_botao(rotulo, icone_nome=icone_nome)
            botao(sup, q, ctx.ui, pygame.Rect(x, rect.y, w, rect.height), rotulo, acao, variante=variante,
                  icone_nome=icone_nome, desabilitado=desab)
            x += w + tokens.E2
        erros = len(self.com_erro())
        if erros:
            status, cor = f"{erros} campo(s) com erro", "perigo"
        elif servico.pendente():
            status, cor = "Alterações não salvas", "alerta"
        else:
            status, cor = "Tudo salvo", "texto_suave"
        f = tema.fonte(tokens.T_CORPO)
        tema.texto(sup, q, status, (x + tokens.E3, rect.centery - f.get_height() // 2), cor=cor,
                   largura_max=max(0, rect.right - x - tokens.E3))
        return rect.bottom + tokens.E4

    def _grupos(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, area: pygame.Rect,
                servico: ServicoConfiguracoes) -> None:
        grupos: dict[str, list[CampoConfig]] = {}
        for c in servico.campos():
            grupos.setdefault(c.grupo, []).append(c)
        colunas = max(1, (area.width + tokens.E3) // (CARTAO_LARGURA_MIN + tokens.E3))
        largura = (area.width - tokens.E3 * (colunas - 1)) // colunas
        topo = [area.y] * colunas
        posicoes: list[tuple[str, list[CampoConfig], pygame.Rect]] = []
        for nome, campos in grupos.items():
            altura = ALTURA_TITULO + 2 * tokens.E3 + sum(_altura_linha(c) for c in campos)
            coluna = topo.index(min(topo))
            posicoes.append((nome, campos, pygame.Rect(area.x + coluna * (largura + tokens.E3), topo[coluna], largura,
                                                       altura)))
            topo[coluna] += altura + tokens.E3
        self._altura = max(topo) - area.y
        self._visivel = area.height
        self.rolagem = max(0, min(self.rolagem, max(0, self._altura - self._visivel)))
        q.rolavel(area, "configuracoes:lista")
        anterior = sup.get_clip()
        sup.set_clip(area.clip(anterior) if anterior else area)
        for nome, campos, rect in posicoes:
            r = rect.move(0, -self.rolagem)
            if r.bottom < area.y or r.y > area.bottom:
                continue
            self._grupo(sup, q if area.contains(r) else None, ctx, r, nome, campos, servico)
        sup.set_clip(anterior)

    def _grupo(self, sup: pygame.Surface, q: tema.Quadro | None, ctx: Contexto, rect: pygame.Rect, nome: str,
               campos: list[CampoConfig], servico: ServicoConfiguracoes) -> None:
        interno = cartao(sup, q, rect, nome)
        y = interno.y
        for c in campos:
            self._linha(sup, q, ctx, pygame.Rect(interno.x, y, interno.width, _altura_linha(c)), c, servico)
            y += _altura_linha(c)

    def _linha(self, sup: pygame.Surface, q: tema.Quadro | None, ctx: Contexto, rect: pygame.Rect, c: CampoConfig,
               servico: ServicoConfiguracoes) -> None:
        valor = servico.valor(c.ident)
        rotulo_w = min(ROTULO_W, rect.width // 2)
        controle_x = rect.x + rotulo_w + tokens.E3
        controle_w = min(CONTROLE_W_MAX, rect.right - controle_x)
        if c.tipo == "booleano":
            interruptor(sup, q, ctx.ui, (rect.x, rect.y + tokens.E1), bool(valor), c.rotulo, "configuracoes:alternar",
                        c.ident, largura_rotulo=rect.width - LARGURA_INTERRUPTOR - tokens.E3)
            self._ajuda(sup, q, rect, c)
            return
        f = tema.fonte(tokens.T_CORPO)
        tema.texto(sup, q, c.rotulo, (rect.x, rect.y + (tokens.ALTURA_CAMPO - f.get_height()) // 2),
                   largura_max=rotulo_w, tooltip=c.ajuda or None)
        if c.tipo == "escolha":
            opcoes = [((c.ident, opcao), opcao) for opcao in c.opcoes]
            segmentado(sup, q, ctx.ui, pygame.Rect(controle_x, rect.y, controle_w, tokens.ALTURA_BOTAO), opcoes,
                       (c.ident, valor), "configuracoes:escolha")
            self._ajuda(sup, q, rect, c)
            return
        ident = PREFIXO_CAMPO + c.ident
        estado = self.textos[ident]
        if not estado.erro and not estado.dica:
            estado.dica = c.ajuda
        campo(sup, q, ctx.ui, pygame.Rect(controle_x, rect.y, controle_w, LINHA_CAMPO_H), estado, ident, t=ctx.t)

    @staticmethod
    def _ajuda(sup: pygame.Surface, q: tema.Quadro | None, rect: pygame.Rect, c: CampoConfig) -> None:
        if c.ajuda:
            tema.texto(sup, q, c.ajuda, (rect.x, rect.bottom - AJUDA_H - tokens.E1), cor="texto_suave",
                       tam=tokens.T_LEGENDA, largura_max=rect.width)

    # ------------------------------------------------------------------ ações

    def acao(self, ctx: Contexto, nome: str, dado: Any) -> bool:
        servico = self._servico(ctx)
        if nome == "alternar":
            servico.definir(str(dado), not bool(servico.valor(str(dado))))
        elif nome == "escolha":
            ident, valor = dado
            servico.definir(str(ident), str(valor))
        elif nome == "salvar":
            self.salvar(ctx)
        elif nome == "descartar":
            servico.descartar()
            self._sincronizar(ctx, forcar=True)
        elif nome == "restaurar":
            ctx.abrir_dialogo(Dialogo(
                "Restaurar os valores padrão?",
                "Todas as configurações desta tela voltam ao padrão e são gravadas agora. "
                "Os comentários dos arquivos YAML ficam como estão.",
                "configuracoes:restaurar_confirmado", rotulo_confirmar="Restaurar", perigo=True,
            ))
        elif nome == "restaurar_confirmado":
            gravados = servico.restaurar_padrao()
            self._sincronizar(ctx, forcar=True)
            ctx.avisar(f"Padrões restaurados ({len(gravados)} valores).", "sucesso")
        else:
            return False
        return True

    def salvar(self, ctx: Contexto) -> None:
        if self.com_erro():
            ctx.avisar("Corrija os campos em vermelho antes de salvar.", "alerta")
            return
        gravados = self._servico(ctx).salvar()
        ctx.avisar(f"Configurações salvas ({len(gravados)} valores)." if gravados else "Nada para salvar.",
                   "sucesso" if gravados else "info")

    def tecla(self, ctx: Contexto, evento: pygame.event.Event) -> bool:
        if evento.type == pygame.KEYDOWN and evento.key == pygame.K_s and evento.mod & pygame.KMOD_CTRL:
            self.salvar(ctx)
            return True
        return False

    def rolar(self, ctx: Contexto, ident: str, passos: int) -> bool:
        if ident != "configuracoes:lista":
            return False
        self.rolagem = max(0, min(max(0, self._altura - self._visivel), self.rolagem - passos * PASSO_ROLAGEM))
        return True
