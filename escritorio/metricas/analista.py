"""Analista de Métricas — diagnóstico determinístico por regras."""

from __future__ import annotations

from dataclasses import dataclass

from escritorio.dados.models import AdMetric

# Limiares configuráveis (podem vir do settings.json no futuro)
THRESHOLDS = {
    "ctr_baixo": 0.01,           # 1%
    "hook_rate_baixo": 0.25,     # 25%
    "conversao_baixa": 0.01,     # 1%
    "cpa_alvo_multiplicador_dados_insuf": 2.0,
    "cpa_alvo_multiplicador_pausar": 1.5,
    "gasto_minimo_multiplicador_cpa": 3.0,
    "dias_consecutivos_escalar": 3,
    "aumento_orcamento_escalar": 0.20,  # 20%
    "intervalo_escalar_dias": 2,
}


@dataclass(slots=True)
class DiagnosticoAnuncio:
    anuncio: str
    campanha: str
    cpa: float
    cpa_alvo: float
    roas: float
    roas_alvo: float
    ctr: float
    hook_rate: float
    conversao: float
    gasto: float
    regra: str
    acao: str  # ESCALAR, PAUSAR, TESTAR_CRIATIVO, TESTAR_PAGINA, AGUARDAR
    detalhes: str


def calcular_metricas(ad: AdMetric, cpa_alvo: float, roas_alvo: float) -> dict[str, float]:
    """Calcula métricas derivadas de um anúncio."""
    cpm = (ad.gasto / ad.impressoes * 1000) if ad.impressoes > 0 else 0.0
    ctr = (ad.cliques / ad.impressoes) if ad.impressoes > 0 else 0.0
    cpc = (ad.gasto / ad.cliques) if ad.cliques > 0 else 0.0
    hook_rate = (ad.plays_3s / ad.impressoes) if ad.impressoes > 0 else 0.0
    conversao = (ad.compras / ad.cliques) if ad.cliques > 0 else 0.0
    cpa = (ad.gasto / ad.compras) if ad.compras > 0 else 0.0
    roas = (ad.receita / ad.gasto) if ad.gasto > 0 else 0.0
    ticket_medio = (ad.receita / ad.compras) if ad.compras > 0 else 0.0

    return {
        "cpm": cpm,
        "ctr": ctr,
        "cpc": cpc,
        "hook_rate": hook_rate,
        "conversao": conversao,
        "cpa": cpa,
        "roas": roas,
        "ticket_medio": ticket_medio,
    }


def diagnosticar_anuncio(ad: AdMetric, cpa_alvo: float = 50.0, roas_alvo: float = 2.0) -> DiagnosticoAnuncio:
    """Aplica regras determinísticas para diagnosticar um anúncio."""
    m = calcular_metricas(ad, cpa_alvo, roas_alvo)

    cpa = m["cpa"]
    roas = m["roas"]
    ctr = m["ctr"]
    hook_rate = m["hook_rate"]
    conversao = m["conversao"]
    gasto = ad.gasto

    # Regra 1: Dados insuficientes
    if gasto < THRESHOLDS["cpa_alvo_multiplicador_dados_insuf"] * cpa_alvo:
        return DiagnosticoAnuncio(
            anuncio=ad.anuncio,
            campanha=ad.campanha,
            cpa=cpa,
            cpa_alvo=cpa_alvo,
            roas=roas,
            roas_alvo=roas_alvo,
            ctr=ctr,
            hook_rate=hook_rate,
            conversao=conversao,
            gasto=gasto,
            regra="DADOS_INSUFICIENTES",
            acao="AGUARDAR",
            detalhes=f"Gasto R$ {gasto:.2f} < {THRESHOLDS['cpa_alvo_multiplicador_dados_insuf']}x CPA alvo (R$ {cpa_alvo:.2f}). Não decida ainda."
        )

    # Regra 2: CTR baixo ou Hook Rate baixo -> Problema no Criativo
    if ctr < THRESHOLDS["ctr_baixo"] or hook_rate < THRESHOLDS["hook_rate_baixo"]:
        problemas = []
        if ctr < THRESHOLDS["ctr_baixo"]:
            problemas.append(f"CTR {ctr:.2%} < {THRESHOLDS['ctr_baixo']:.0%}")
        if hook_rate < THRESHOLDS["hook_rate_baixo"]:
            problemas.append(f"Hook Rate {hook_rate:.2%} < {THRESHOLDS['hook_rate_baixo']:.0%}")
        return DiagnosticoAnuncio(
            anuncio=ad.anuncio,
            campanha=ad.campanha,
            cpa=cpa,
            cpa_alvo=cpa_alvo,
            roas=roas,
            roas_alvo=roas_alvo,
            ctr=ctr,
            hook_rate=hook_rate,
            conversao=conversao,
            gasto=gasto,
            regra="PROBLEMA_CRIATIVO",
            acao="TESTAR_CRIATIVO",
            detalhes=" | ".join(problemas) + " → Teste novos ganchos mantendo o ângulo."
        )

    # Regra 3: CTR ok e conversão baixa -> Problema na Página/Oferta
    if conversao < THRESHOLDS["conversao_baixa"]:
        return DiagnosticoAnuncio(
            anuncio=ad.anuncio,
            campanha=ad.campanha,
            cpa=cpa,
            cpa_alvo=cpa_alvo,
            roas=roas,
            roas_alvo=roas_alvo,
            ctr=ctr,
            hook_rate=hook_rate,
            conversao=conversao,
            gasto=gasto,
            regra="PROBLEMA_PAGINA_OFERTA",
            acao="TESTAR_PAGINA",
            detalhes=f"Conversão {conversao:.2%} < {THRESHOLDS['conversao_baixa']:.0%} → Revisar promessa, prova, preço, checkout."
        )

    # Regra 4: Escalar - CPA ≤ alvo E ROAS ≥ alvo
    if cpa <= cpa_alvo and roas >= roas_alvo:
        return DiagnosticoAnuncio(
            anuncio=ad.anuncio,
            campanha=ad.campanha,
            cpa=cpa,
            cpa_alvo=cpa_alvo,
            roas=roas,
            roas_alvo=roas_alvo,
            ctr=ctr,
            hook_rate=hook_rate,
            conversao=conversao,
            gasto=gasto,
            regra="ESCALAR",
            acao="ESCALAR",
            detalhes=f"CPA R$ {cpa:.2f} ≤ alvo R$ {cpa_alvo:.2f} E ROAS {roas:.2f} ≥ alvo {roas_alvo:.2f} → ESCALAR: +20% orçamento a cada 48h."
        )

    # Regra 5: Pausar - CPA > 1.5x alvo COM gasto ≥ 3x CPA alvo
    if cpa > THRESHOLDS["cpa_alvo_multiplicador_pausar"] * cpa_alvo and gasto >= THRESHOLDS["gasto_minimo_multiplicador_cpa"] * cpa_alvo:
        return DiagnosticoAnuncio(
            anuncio=ad.anuncio,
            campanha=ad.campanha,
            cpa=cpa,
            cpa_alvo=cpa_alvo,
            roas=roas,
            roas_alvo=roas_alvo,
            ctr=ctr,
            hook_rate=hook_rate,
            conversao=conversao,
            gasto=gasto,
            regra="PAUSAR",
            acao="PAUSAR",
            detalhes=f"CPA R$ {cpa:.2f} > {THRESHOLDS['cpa_alvo_multiplicador_pausar']}x alvo R$ {cpa_alvo:.2f} COM gasto R$ {gasto:.2f} ≥ {THRESHOLDS['gasto_minimo_multiplicador_cpa']}x CPA alvo → PAUSAR."
        )

    # Caso padrão: aguardar mais dados
    return DiagnosticoAnuncio(
        anuncio=ad.anuncio,
        campanha=ad.campanha,
        cpa=cpa,
        cpa_alvo=cpa_alvo,
        roas=roas,
        roas_alvo=roas_alvo,
        ctr=ctr,
        hook_rate=hook_rate,
        conversao=conversao,
        gasto=gasto,
        regra="AGUARDAR",
        acao="AGUARDAR",
        detalhes="Não atende critérios claros de escalar/pausar. Continue monitorando."
    )


def gerar_resumo_analista(
    metrics: list[AdMetric],
    cpa_alvo: float = 50.0,
    roas_alvo: float = 2.0,
    max_items: int = 5
) -> str:
    """Gera resumo textual para o Diretor (limitado a ~1500 chars)."""
    if not metrics:
        return "Sem métricas para analisar."

    diagnosticos = [diagnosticar_anuncio(m, cpa_alvo, roas_alvo) for m in metrics]

    # Agrupa por ação
    por_acao: dict[str, list[DiagnosticoAnuncio]] = {}
    for d in diagnosticos:
        por_acao.setdefault(d.acao, []).append(d)

    lines = ["=== RESUMO DO ANALISTA DE MÉTRICAS ==="]

    # Top para escalar
    escalar = por_acao.get("ESCALAR", [])
    if escalar:
        lines.append(f"\n🟢 ESCALAR ({len(escalar)}):")
        for d in escalar[:max_items]:
            lines.append(f"  • {d.anuncio} ({d.campanha}): CPA R$ {d.cpa:.2f}, ROAS {d.roas:.2f}")

    # Top para pausar
    pausar = por_acao.get("PAUSAR", [])
    if pausar:
        lines.append(f"\n🔴 PAUSAR ({len(pausar)}):")
        for d in pausar[:max_items]:
            lines.append(f"  • {d.anuncio} ({d.campanha}): CPA R$ {d.cpa:.2f} (alvo R$ {cpa_alvo:.2f})")

    # Problema criativo
    criativo = por_acao.get("TESTAR_CRIATIVO", [])
    if criativo:
        lines.append(f"\n🟡 TESTAR CRIATIVO ({len(criativo)}):")
        for d in criativo[:max_items]:
            lines.append(f"  • {d.anuncio}: CTR {d.ctr:.2%}, Hook {d.hook_rate:.2%}")

    # Problema página
    pagina = por_acao.get("TESTAR_PAGINA", [])
    if pagina:
        lines.append(f"\n🟠 TESTAR PÁGINA ({len(pagina)}):")
        for d in pagina[:max_items]:
            lines.append(f"  • {d.anuncio}: Conv. {d.conversao:.2%}")

    # Aguardar
    aguardar = por_acao.get("AGUARDAR", [])
    if aguardar:
        lines.append(f"\n⚪ AGUARDAR ({len(aguardar)}): dados insuficientes ou sem decisão clara")

    # Ganchos dos 3 melhores (por ROAS) - filtra métricas originais com compras > 0
    metricas_com_compras = [(m, d) for m, d in zip(metrics, diagnosticos) if m.compras > 0]
    melhores = sorted(
        metricas_com_compras,
        key=lambda x: x[1].roas,
        reverse=True
    )[:3]
    if melhores:
        lines.append("\n🎯 TOP 3 GANCHOS (por ROAS):")
        for i, (m, d) in enumerate(melhores, 1):
            lines.append(f"  {i}. {d.anuncio} — ROAS {d.roas:.2f}, CPA R$ {d.cpa:.2f}")

    result = "\n".join(lines)
    # Limita a ~1500 chars
    if len(result) > 1500:
        result = result[:1497] + "..."
    return result
