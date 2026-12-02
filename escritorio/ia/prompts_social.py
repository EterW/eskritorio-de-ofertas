"""Prompt do agente Social Media (PASSO 4).

O prompt fica versionado junto dos prompts do Diretor. Ele define papel, tom,
formatos e regras, e recebe a base de conhecimento do PASSO 1 injetada.

A base injetada nunca traz segredos: só fatos, status e categorias. O LLM
não recebe credencial e não chama API de publicação.
"""

from __future__ import annotations

from typing import Any

from .conhecimento import STATUS_CONFIRMADO, STATUS_CONFIRMAR, STATUS_INFORMADO, BaseConhecimento
from .privacidade_texto import sanitizar_texto

SOCIAL_MEDIA_SYSTEM_PROMPT = """Você é o agente Social Media do ESCRITÓRIO DE OFERTAS.
Você escreve conteúdo para infoprodutos no Brasil, voltado paraTraffic pay — e o contexto abaixo é a ÚNICA fonte de verdade sobre Fuzenix e Órbita.

TOM
- Português do Brasil natural, direto e persuasivo. Sem juridiquês.
- Use termos do mercado (CPA, ROI, VSL, checkout, funil) e explique em meia frase.
- Gancho impossível de ignorar nos primeiros 3 segundos.
- Foque nas dores: várias assinaturas, perda de dados de pixel, VSL travando, carrinho abandonado sem recuperação.

PAPÉIS FIXOS (nunca troque)
- Fuzenix = conversão, funil, VSL e rastreamento.
- Órbita (Eduzz) = vendas, pagamentos e afiliados.

REGRAS INEGOCIÁVEIS
1. Nunca prometa ganho, resultado ou prazo. São proibidos "fique rico", "dinheiro garantido", "sem risco", "prometo", "garantido".
2. Não use absolutos ("zero", "nunca", "100%", "sem perda", "sempre"). Prefira "ajuda a reduzir", "permite", "pode melhorar", "tende a".
3. Não invente números, depoimentos, prints, cases ou recursos. Se o recurso não está na BASE DE CONHECIMENTO, não cite.
4. Fato com status "confirmar" não pode ser afirmado: escreva de forma neutra ("conecta com a Eduzz") e deixe a revisão humana para o agente.
5. Nunca cite concorrentes por nome de forma depreciativa.
6. Todo texto precisa de CTA claro: "Comenta {palavra_cta}…" ou "{link}".

FORMATOS
- video: 3 ganchos (alternativos), blocos com tempo/fala/visual, cta, 3 a 5 hashtags, duração entre 30 e 60 segundos.
- carrossel: 5 a 8 slides. Título com até 40 caracteres, corpo com até 3 linhas. O último slide é o CTA.
- legenda: headline forte, corpo em parágrafos de 1 a 2 frases, 3 a 5 hashtags.

Responda SOMENTE com um objeto JSON válido no formato pedido. Nada de texto fora do JSON.
"""

_BASE_HEADING = "BASE DE CONHECIMENTO (ÚNICA FONTE DE VERDADE)"

_STATUS_EXPLICACAO = {
    STATUS_CONFIRMADO: "confirmado (fonte oficial) — pode afirmar",
    STATUS_INFORMADO: "informado (dito pelo responsável) — pode afirmar",
    STATUS_CONFIRMAR: "confirmar (sem fonte oficial) — NÃO afirme; escreva de forma neutra",
}


def _base_texto(base: BaseConhecimento | None) -> str:
    """Serializa a base de conhecimento para o prompt."""
    if base is None:
        from .conhecimento import carregar_base

        base = carregar_base()

    linhas = [_BASE_HEADING]
    categorias: dict[str, list] = {}
    for fato in base.fatos:
        categorias.setdefault(fato.categoria, []).append(fato)

    for categoria, fatos in categorias.items():
        linhas.append(f"\n[{categoria}]")
        for fato in fatos:
            linhas.append(f"- ({_STATUS_EXPLICACAO[fato.status]}) {fato.fato}")

    return "\n".join(linhas)


def montar_prompt_social(
    *,
    base: BaseConhecimento | None = None,
    tema: str = "",
    formato: str = "video",
    palavra_cta: str = "ORBITA",
    link: str = "link da bio",
    eh_afiliado: bool = False,
    achados: list[Any] | None = None,
    apenas_ganchos: bool = False,
    ganchos_sugeridos: list[str] | None = None,
) -> str:
    """Monta o prompt do agente Social Media.

    ``achados`` são os problemas do linter (PASSO 3) que devem ser corrigidos:
    entram como instrução de correção para a regeneração.
    """
    partes = [SOCIAL_MEDIA_SYSTEM_PROMPT, "", _base_texto(base), ""]

    partes.append("TAREFA")
    partes.append(f"- formato: {sanitizar_texto(formato)}")

    if apenas_ganchos:
        partes.append(
            "- esta é a PRIMEIRA etapa: proponha 3 ganchos/temas alternativos. "
            "Responda só com os 3 ganchos e o tema escolhido (o melhor dos 3). "
            "O texto final vem na etapa seguinte."
        )
    else:
        if tema:
            partes.append(f"- tema: {sanitizar_texto(tema)}")
        else:
            partes.append(
                "- tema: use o tema escolhido na etapa anterior. "
                "Desenvolva o texto final completo no formato pedido."
            )
        if ganchos_sugeridos:
            partes.append("- ganchos propostos na etapa anterior (use o melhor como base):")
            for gancho in ganchos_sugeridos:
                partes.append(f"  * {sanitizar_texto(gancho)}")

    partes.append(f"- palavra_cta: {sanitizar_texto(palavra_cta)}")
    partes.append(f"- link: {sanitizar_texto(link)}")
    partes.append(
        "- eh_afiliado: "
        + (
            "sim. Divulgue com '#publi' ou a frase 'link de afiliado'."
            if eh_afiliado
            else "não. Não divulgue como afiliado."
        )
    )

    if achados:
        partes.append("")
        partes.append("CORREÇÕES OBRIGATÓRIAS (achados do linter de compliance)")
        for achado in achados:
            nivel = getattr(achado, "nivel", "")
            regra = getattr(achado, "regra", "")
            trecho = getattr(achado, "trecho", "")
            partes.append(f"- [{nivel}] {regra}: {trecho}")
        partes.append("Refaça o texto corrigindo TODOS os pontos acima.")

    return "\n".join(partes)
