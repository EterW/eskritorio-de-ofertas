"""Barra de ferramentas (topo do mapa), ícones desenhados por código e tela de Ajuda.

Padrão de programa de escritório: as ações ficam numa barra logo abaixo do
título, com ícone + rótulo, a ação principal destacada e "Ajuda" na ponta
direita. Cada botão registra no ``Quadro`` um clicável ``("barra", chave)``.
"""

from __future__ import annotations

import math
import pygame

from .tema import (
    ACOES_H,
    ACOES_Y,
    COR,
    G,
    MAPA_W,
    PAD,
    TAM_DADO,
    TAM_PEQ,
    TAM_SUB,
    Quadro,
    caixa,
    com_regiao,
    fonte,
    quebrar_linhas,
    separador,
    texto,
)

# (chave, rótulo, ícone, dica). None = separador de grupo.
BOTOES: list[tuple[str, str, str, str] | None] = [
    ("coletar", "Coletar ofertas", "busca", "Busca ofertas nas fontes configuradas (ou simuladas, se não houver fonte)."),
    ("plano", "Plano do dia", "calendario", "Gera o plano de tarefas e o briefing de hoje."),
    ("relatorio", "Relatório", "documento", "Grava o relatório diário em relatorios/."),
    None,
    ("fila", "Enviar fila", "aviao", "Envia as mensagens aprovadas para Telegram/Discord."),
    ("enviar", "Novo alerta", "sino", "Escreve um alerta para enviar pelo mensageiro."),
    ("caixa", "Registrar caixa", "cifrao", "Registra um aporte no caixa: /deposito <valor>."),
    None,
    ("squads", "Squads", "grupo", "Equipes que trabalham em sequência e param para você aprovar (/squad <pedido>)."),
]
PRINCIPAL = "coletar"
BOTAO_H = 28


# ===================================================================== ícones

def icone(sup: pygame.Surface, nome: str, centro: tuple[int, int], cor: tuple[int, int, int]) -> None:
    """Ícones 14×14 em traço, no estilo da UI."""
    x, y = centro
    if nome == "busca":
        pygame.draw.circle(sup, cor, (x - 2, y - 2), 5, 2)
        pygame.draw.line(sup, cor, (x + 2, y + 2), (x + 6, y + 6), 3)
    elif nome == "calendario":
        pygame.draw.rect(sup, cor, (x - 6, y - 5, 13, 12), 2, border_radius=2)
        pygame.draw.line(sup, cor, (x - 6, y - 1), (x + 6, y - 1), 2)
        for dx in (-3, 3):
            pygame.draw.line(sup, cor, (x + dx, y - 7), (x + dx, y - 4), 2)
    elif nome == "documento":
        pygame.draw.rect(sup, cor, (x - 5, y - 7, 11, 14), 2, border_radius=1)
        for dy in (-3, 0, 3):
            pygame.draw.line(sup, cor, (x - 2, y + dy), (x + 3, y + dy), 1)
    elif nome == "aviao":
        pygame.draw.polygon(sup, cor, [(x - 7, y), (x + 7, y - 6), (x + 2, y + 7), (x - 1, y + 2)], 2)
        pygame.draw.line(sup, cor, (x - 1, y + 2), (x + 7, y - 6), 1)
    elif nome == "sino":
        pygame.draw.arc(sup, cor, (x - 6, y - 7, 12, 14), 0, math.pi, 2)
        pygame.draw.line(sup, cor, (x - 6, y), (x - 6, y + 3), 2)
        pygame.draw.line(sup, cor, (x + 5, y), (x + 5, y + 3), 2)
        pygame.draw.line(sup, cor, (x - 7, y + 4), (x + 6, y + 4), 2)
        pygame.draw.circle(sup, cor, (x, y + 7), 2)
    elif nome == "cifrao":
        pygame.draw.circle(sup, cor, (x, y), 7, 2)
        f = fonte(TAM_PEQ, negrito=True)
        img = f.render("$", True, cor)
        sup.blit(img, (x - img.get_width() // 2, y - img.get_height() // 2))
    elif nome == "ajuda":
        pygame.draw.circle(sup, cor, (x, y), 7, 2)
        f = fonte(TAM_PEQ, negrito=True)
        img = f.render("?", True, cor)
        sup.blit(img, (x - img.get_width() // 2, y - img.get_height() // 2))
    elif nome == "resumo":
        for i, h in enumerate((5, 9, 12)):
            pygame.draw.rect(sup, cor, (x - 6 + i * 5, y + 6 - h, 3, h))
    elif nome == "etiqueta":
        pygame.draw.polygon(sup, cor, [(x - 6, y - 6), (x + 1, y - 6), (x + 7, y), (x + 1, y + 6), (x - 6, y + 6)], 2)
        pygame.draw.circle(sup, cor, (x - 3, y - 3), 1)
    elif nome == "funil":
        pygame.draw.polygon(sup, cor, [(x - 7, y - 6), (x + 7, y - 6), (x + 1, y + 1), (x + 1, y + 7),
                                       (x - 1, y + 7), (x - 1, y + 1)], 2)
    elif nome == "chip":
        pygame.draw.rect(sup, cor, (x - 5, y - 5, 10, 10), 2, border_radius=2)
        for d in (-2, 2):
            for a, b in (((x + d, y - 8), (x + d, y - 6)), ((x + d, y + 6), (x + d, y + 8)),
                         ((x - 8, y + d), (x - 6, y + d)), ((x + 6, y + d), (x + 8, y + d))):
                pygame.draw.line(sup, cor, a, b, 1)
    elif nome == "grupo":
        for dx, r in ((-5, 3), (5, 3), (0, 4)):
            pygame.draw.circle(sup, cor, (x + dx, y - 3 - (1 if dx == 0 else 0)), r, 2 if dx == 0 else 1)
        pygame.draw.arc(sup, cor, (x - 7, y + 1, 14, 10), 0, math.pi, 2)
    elif nome == "balao":
        pygame.draw.rect(sup, cor, (x - 7, y - 6, 14, 10), 2, border_radius=3)
        pygame.draw.polygon(sup, cor, [(x - 3, y + 4), (x + 1, y + 4), (x - 4, y + 8)])


def spinner(sup: pygame.Surface, centro: tuple[int, int], t: float, cor: str = "destaque", raio: int = 6) -> None:
    """Indicador girando (IA pensando)."""
    for i in range(8):
        a = t * 6 + i * (math.pi / 4)
        intensidade = (i + 1) / 8
        c = tuple(int(COR["superficie"][k] + (COR[cor][k] - COR["superficie"][k]) * intensidade) for k in range(3))
        pygame.draw.circle(sup, c, (centro[0] + int(raio * math.cos(a)), centro[1] + int(raio * math.sin(a))), 2)


# ===================================================================== barra

def _largura(rotulo: str) -> int:
    return fonte(TAM_DADO, negrito=True).size(rotulo)[0] + 14 + 3 * G + 2 * G


def rects_barra() -> dict[str, pygame.Rect]:
    """Posição de cada botão (fonte única para desenho, clique e testes)."""
    y = ACOES_Y + (ACOES_H - BOTAO_H) // 2
    x = PAD
    rects: dict[str, pygame.Rect] = {}
    for item in BOTOES:
        if item is None:
            x += 3 * G
            continue
        chave, rotulo, _, _ = item
        w = _largura(rotulo)
        rects[chave] = pygame.Rect(x, y, w, BOTAO_H)
        x += w + 2 * G
    w = _largura("Ajuda")
    rects["ajuda"] = pygame.Rect(MAPA_W - PAD - w, y, w, BOTAO_H)
    return rects


def draw_barra_ferramentas(sup: pygame.Surface, q: Quadro | None, *, desabilitados: dict[str, str] | None = None,
                           mouse: tuple[int, int] | None = None) -> None:
    desabilitados = desabilitados or {}

    def desenhar() -> None:
        pygame.draw.rect(sup, COR["superficie"], (0, ACOES_Y, MAPA_W, ACOES_H))
        separador(sup, 0, MAPA_W, ACOES_Y + ACOES_H - 1)
        rects = rects_barra()
        itens = [b for b in BOTOES if b is not None] + [("ajuda", "Ajuda", "ajuda", "O que é cada parte da tela e os atalhos (F1).")]
        anterior: pygame.Rect | None = None
        for item in BOTOES:  # separadores de grupo
            if item is None and anterior is not None:
                sx = anterior.right + 2 * G - 1
                pygame.draw.line(sup, COR["borda"], (sx, anterior.y + 4), (sx, anterior.bottom - 4))
            elif item is not None:
                anterior = rects[item[0]]
        for chave, rotulo, ico, dica in itens:
            r = rects[chave]
            off = chave in desabilitados
            sobre = mouse is not None and r.collidepoint(mouse) and not off
            principal = chave == PRINCIPAL and not off
            if principal:
                pygame.draw.rect(sup, COR["destaque"] if not sobre else (120, 214, 250), r, border_radius=6)
                cor_txt = COR["fundo"]
            else:
                caixa(sup, r, fundo="hover" if sobre else "elevada", borda="destaque" if sobre else "borda", raio=6)
                cor_txt = COR["texto_2"] if off else COR["texto"]
            icone(sup, ico, (r.x + 2 * G + 7, r.centery), cor_txt)
            texto(sup, q, rotulo, (r.x + 2 * G + 14 + 2 * G, r.y + 5), cor=cor_txt, tam=TAM_DADO,
                  negrito=principal)
            if q is not None:
                q.tooltip(r, desabilitados.get(chave) or dica)
                if not off:
                    q.clicavel(r, "barra", chave)

    com_regiao(q, "barra", desenhar)


# ===================================================================== ajuda

AJUDA_RECT = pygame.Rect(110, 94, 700, 554)
SECOES_AJUDA: list[tuple[str, list[tuple[str, str]]]] = [
    ("Onde está cada coisa", [
        ("Topo", "Situação geral, contador da próxima oferta, IA em uso e quem precisa de você."),
        ("Barra de ferramentas", "As ações do dia: coletar ofertas, plano, relatório, mensagens e caixa."),
        ("Escritório", "Clique num funcionário para ver o que ele está fazendo e pausar."),
        ("Painel à direita", "Resumo, ofertas, funil de mídia, IA e mensageiro (Telegram/Discord)."),
        ("Chat embaixo", "Converse com o Diretor; ele responde com a IA escolhida."),
    ]),
    ("Atalhos", [
        ("F1", "Abre e fecha esta ajuda"),
        ("Ctrl+I", "Abre o painel de IA"),
        ("Enter", "Envia a mensagem do chat"),
        ("Esc", "Fecha menus, cartões e esta ajuda"),
    ]),
    ("Comandos do chat", [
        ("/squad", "Monta uma equipe para um trabalho (ex.: /squad anúncios para a melhor oferta)"),
        ("/checar", "Checa promessas e política de anúncio de um texto (ex.: /checar <texto>)"),
        ("/margem", "Calcula margem, CPA máximo e ROAS mínimo (só /margem usa a melhor oferta)"),
        ("/campanha", "A meta cabe no orçamento? (ex.: /campanha orcamento=150 cpa=30 meta=5)"),
        ("/semanal", "Leitura da semana: o que escalar, pausar e testar (precisa de /importar)"),
        ("/rh", "Situação da equipe; /contratar <área> e /demitir <nome>"),
        ("/ia · /deposito", "Troca a IA (ex.: /ia groq) · registra dinheiro no caixa"),
    ]),
]


def draw_ajuda(sup: pygame.Surface, q: Quadro | None) -> None:
    def desenhar() -> None:
        veu = pygame.Surface(sup.get_size(), pygame.SRCALPHA)
        veu.fill((0, 0, 0, 140))
        sup.blit(veu, (0, 0))
        r = AJUDA_RECT
        caixa(sup, r, fundo="elevada", borda="destaque", raio=10)
        texto(sup, q, "Ajuda", (r.x + PAD + 22, r.y + PAD - 2), cor="texto", tam=TAM_SUB, negrito=True)
        icone(sup, "ajuda", (r.x + PAD + 8, r.y + PAD + 9), COR["destaque"])
        fechar = pygame.Rect(r.right - PAD - 80, r.y + PAD - 4, 80, 28)
        caixa(sup, fechar, fundo="hover", borda="borda", raio=6)
        texto(sup, q, "Fechar", (fechar.centerx, fechar.y + 5), alinhar="centro")
        if q is not None:
            q.clicavel(r, "nada", None)       # clique no cartão não fecha
            q.clicavel(fechar, "ajuda", None)
        y = r.y + PAD + 40
        for titulo, linhas in SECOES_AJUDA:
            texto(sup, q, titulo.upper(), (r.x + PAD, y), cor="destaque", tam=TAM_PEQ, negrito=True)
            y += 20
            for chave, desc in linhas:
                texto(sup, q, chave, (r.x + PAD, y), cor="texto", tam=TAM_DADO, negrito=True)
                texto(sup, q, desc, (r.x + PAD + 170, y), cor="texto_2", tam=TAM_DADO,
                      largura_max=r.width - 2 * PAD - 170)
                y += 21
            y += 10

    com_regiao(q, "ajuda", desenhar)


# ===================================================================== painel de resultado

RESULTADO_RECT = pygame.Rect(90, 100, 740, 540)
COR_LINHA = (("[alto]", "erro"), ("[medio]", "alerta"), ("[baixo]", "texto_2"), ("Veredito: NÃO", "erro"),
             ("Veredito: AJUSTAR", "alerta"), ("Veredito: PODE", "sucesso"))


def draw_resultado(sup: pygame.Surface, q: Quadro | None, titulo: str, conteudo: str) -> None:
    """Relatório de um procedimento (checagem, margem, campanha, semanal), com cor por gravidade."""
    def desenhar() -> None:
        veu = pygame.Surface(sup.get_size(), pygame.SRCALPHA)
        veu.fill((0, 0, 0, 130))
        sup.blit(veu, (0, 0))
        r = RESULTADO_RECT
        caixa(sup, r, fundo="elevada", borda="destaque", raio=10)
        texto(sup, q, titulo, (r.x + PAD, r.y + PAD - 2), cor="texto", tam=TAM_SUB, negrito=True,
              largura_max=r.width - 2 * PAD - 100)
        fechar = pygame.Rect(r.right - PAD - 80, r.y + PAD - 4, 80, 28)
        caixa(sup, fechar, fundo="hover", borda="borda", raio=6)
        texto(sup, q, "Fechar", (fechar.centerx, fechar.y + 5), alinhar="centro")
        if q is not None:
            q.clicavel(r, "nada", None)
            q.clicavel(fechar, "resultado_fechar", None)
        f = fonte(TAM_DADO)
        y = r.y + PAD + 36
        limite = r.bottom - PAD - 18
        largura = r.width - 2 * PAD
        for bruta in conteudo.splitlines():
            cor = next((c for prefixo, c in COR_LINHA if bruta.startswith(prefixo)), None)
            cabeca = bruta.split("(")[0].split(":")[0].strip()
            titulo_secao = bool(cabeca) and cabeca.isupper() and (bruta.isupper() or bruta.endswith(":"))
            cor = cor or ("destaque" if titulo_secao else "texto")
            for parte in (quebrar_linhas(f, bruta, largura) if bruta.strip() else [""]):
                if y > limite:
                    texto(sup, q, "… (continua no arquivo em relatorios/)", (r.x + PAD, limite + 2), cor="texto_2",
                          tam=TAM_PEQ)
                    return
                texto(sup, q, parte, (r.x + PAD, y), cor=cor, tam=TAM_DADO, negrito=titulo_secao)
                y += 19
        texto(sup, q, "Procedimentos inspirados no goose-skills (MIT) · contas por regra, sem IA",
              (r.x + PAD, r.bottom - PAD - 14), cor="texto_2", tam=TAM_PEQ)

    com_regiao(q, "resultado", desenhar)


def ajuda_cabe() -> bool:
    """Usado em teste: o conteúdo da ajuda cabe no cartão."""
    linhas = sum(len(v) for _, v in SECOES_AJUDA)
    altura = PAD + 40 + len(SECOES_AJUDA) * 30 + linhas * 21
    return altura < AJUDA_RECT.height
