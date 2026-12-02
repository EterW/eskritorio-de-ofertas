"""RELATÓRIO do agente NSI: Markdown + JSON em ``settings.reports_dir / "ofertas"``.

As seções são exatamente as 10 da especificação
(docs/agente_nsi_ofertas.md, seção RELATÓRIO):

1. Resumo e veredito
2. Origem do tráfego
3. Funil e métricas de funil
4. Estimativas
5. Análise técnica (stack, rastreamento, UTMs)
6. Sinais de escala
7. Pontos de atenção e risco
8. Como replicar
9. Orçamento de teste
10. Fontes e limitações

Regra dura: todo número sai com a etiqueta de origem (medido | estimado |
informado_pelo_dono | indisponivel). Nada é inventado e nenhum segredo é
escrito no arquivo.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..ia.nsi_schema import Metrica
from .nsi_pipeline import ResultadoPipeline

logger = logging.getLogger(__name__)

SUBDIR = "ofertas"

TITULOS: tuple[str, ...] = (
    "1. Resumo e veredito",
    "2. Origem do tráfego",
    "3. Funil e métricas de funil",
    "4. Estimativas",
    "5. Análise técnica (stack, rastreamento, UTMs)",
    "6. Sinais de escala",
    "7. Pontos de atenção e risco",
    "8. Como replicar",
    "9. Orçamento de teste",
    "10. Fontes e limitações",
)

INDISPONIVEL = "indisponível"
MOTIVO_FORA_DO_HTML = "não aparece no HTML da página"
E_MEDIDO, E_ESTIMADO, E_INFORMADO = "[medido]", "[estimado]", "[informado_pelo_dono]"
MARCAS_ORIGEM = (E_MEDIDO, E_ESTIMADO, E_INFORMADO, "[indisponivel]", INDISPONIVEL, "[hipótese]")
FONTES_MEDIDAS = frozenset({"html", "url", "utm", "página"})
FONTE_DONO = "informado pelo dono"
# Seções de dados (o número precisa de etiqueta); na 8 vale para valor em dinheiro.
SECOES_DE_DADOS = frozenset({"1", "2", "3", "4", "5", "6", "9"})
CAMPANHA_DO_DONO = (("anuncios_ativos", "anúncios ativos"), ("dias_no_ar", "dias no ar"), ("versoes", "versões"))
_RE_URL = re.compile(r"https?://\S+")
_RE_DIGITO = re.compile(r"\d")


def _tem_numero(texto: str) -> bool:
    return bool(_RE_DIGITO.search(_RE_URL.sub("", texto)))


def _rotular(linha: str, etiqueta: str) -> str:
    """Linha calculada/medida por outro módulo: ganha a etiqueta se tiver número e ainda não tiver origem."""
    if _tem_numero(linha) and not any(m in linha for m in MARCAS_ORIGEM):
        return f"{linha} {etiqueta}"
    return linha


def _fonte_rotulada(fonte: str) -> str:
    if fonte in FONTES_MEDIDAS:
        return f"{E_MEDIDO} {fonte}"
    if fonte == FONTE_DONO:
        return E_INFORMADO
    return f"{E_ESTIMADO} {fonte}".strip()


def linhas_sem_etiqueta(markdown: str) -> list[str]:
    """Linhas de dado com número e sem etiqueta de origem (a regra dura do relatório)."""
    secao = ""
    ruins: list[str] = []
    for linha in markdown.splitlines():
        if linha.startswith("## "):
            secao = linha[3:].split(".", 1)[0].strip()
            continue
        if not linha.lstrip().startswith(("- ", "|")) or not _tem_numero(linha):
            continue
        dentro = secao in SECOES_DE_DADOS or (secao == "8" and "R$" in linha)
        if dentro and not any(m in linha for m in MARCAS_ORIGEM):
            ruins.append(linha)
    return ruins


@dataclass(slots=True)
class RelatorioNSI:
    """Relatório pronto para gravar: seções em texto e o JSON estruturado."""

    caminho_md: Path
    caminho_json: Path
    markdown: str
    dados: dict[str, Any]
    secoes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "caminho_md": str(self.caminho_md),
            "caminho_json": str(self.caminho_json),
            "secoes": list(self.secoes),
        }


def _dominio(url: str) -> str:
    """Domínio da URL, limpo para nome de arquivo."""

    host = urlsplit(url).hostname or "oferta"
    return re.sub(r"[^a-z0-9.-]+", "-", host.lower()).strip("-") or "oferta"


def _num(metrica: Metrica | None, casas: int = 2, prefixo: str = "") -> str:
    """Número com etiqueta de origem, ou 'indisponível'."""

    if metrica is None or not metrica.disponivel:
        return _indisponivel((metrica.nota if metrica is not None else "") or MOTIVO_FORA_DO_HTML)
    return metrica.formatado(casas=casas, prefixo=prefixo)


def _indisponivel(motivo: str = "") -> str:
    return f"{INDISPONIVEL} — {motivo}" if motivo else INDISPONIVEL


def _texto(valor: Any) -> str:
    """Texto com a etiqueta de origem (TextoOrigem) ou 'indisponível'."""

    if valor is None:
        return INDISPONIVEL
    if hasattr(valor, "formatado"):
        if not getattr(valor, "disponivel", True) or not getattr(valor, "valor", "x"):
            return _indisponivel(getattr(valor, "nota", "") or MOTIVO_FORA_DO_HTML)
        return valor.formatado()
    return str(valor) or INDISPONIVEL


def _lista(valores: list[str], vazio: str = INDISPONIVEL, etiqueta: str = "") -> str:
    if not valores:
        return vazio
    return ", ".join(valores) + (f" {etiqueta}" if etiqueta else "")


def _medido(valor: str, motivo_vazio: str) -> str:
    return f"{valor} {E_MEDIDO}" if valor else _indisponivel(motivo_vazio)


def _gerar_secoes(resultado: ResultadoPipeline) -> list[str]:
    """Monta as 10 seções em Markdown."""

    ficha = resultado.ficha
    comando = resultado.comando
    estim = resultado.estimativa
    orcam = resultado.orcamento
    veredito = resultado.veredito

    linhas: list[str] = []

    # ---------------- 1. Resumo e veredito ----------------
    linhas.append(f"## {TITULOS[0]}")
    linhas.append("")
    linhas.append(f"- URL analisada: {comando.url}")
    linhas.append(f"- Nível da análise: {comando.nivel} {E_INFORMADO}")
    nome = _texto(ficha.nome) if ficha else INDISPONIVEL
    linhas.append(f"- Oferta: {nome}")
    if veredito:
        linhas.append(f"- Veredito: **{veredito.classe}** (nota {veredito.nota}/100 {E_ESTIMADO})")
        linhas.append("")
        linhas.append("Justificativa:")
        for linha in veredito.justificativa:
            linhas.append(f"- {_rotular(linha, E_ESTIMADO)}")
    else:
        linhas.append("- Veredito: indisponível (nível 1 e 2 não produzem veredito)")
    if resultado.erros:
        linhas.append("")
        linhas.append("Erros da análise:")
        for erro in resultado.erros:
            linhas.append(f"- {_rotular(erro, E_MEDIDO)}")
    linhas.append("")

    # ---------------- 2. Origem do tráfego ----------------
    linhas.append(f"## {TITULOS[1]}")
    linhas.append("")
    trafego = resultado.trafego
    if trafego and trafego.origens:
        linhas.append("| origem | evidência | fonte |")
        linhas.append("| --- | --- | --- |")
        for item in trafego.origens:
            linhas.append(f"| {item.get('origem', '')} | {item.get('evidencia', '')} | "
                          f"{_fonte_rotulada(str(item.get('fonte', '')))} |")
    elif ficha and ficha.origem_trafego:
        linhas.append("| origem | evidência | fonte |")
        linhas.append("| --- | --- | --- |")
        for item in ficha.origem_trafego:
            linhas.append(f"| {item.get('origem', '')} | {item.get('evidencia', '')} | {item.get('fonte', '')} |")
    else:
        linhas.append(INDISPONIVEL)
    linhas.append("")
    if trafego and trafego.utms:
        linhas.append(f"UTMs observadas na URL: {_lista(trafego.utms, etiqueta=E_MEDIDO)}")
    else:
        linhas.append(f"UTMs observadas na URL: {INDISPONIVEL}")
    linhas.append("")
    informados = [f"{float(comando.parametros[chave]):g} {nome} {E_INFORMADO}" for chave, nome in CAMPANHA_DO_DONO
                  if isinstance(comando.parametros.get(chave), int | float)]
    if informados:
        linhas.append("Números de campanha (o que o dono viu): " + " · ".join(informados))
    else:
        linhas.append(
            "Números de campanha (anúncios ativos, dias no ar, versões): indisponível — "
            "exigem acesso à conta do dono ou à API configurada."
        )
    if trafego and trafego.lacunas:
        linhas.append("")
        linhas.append("Lacunas da leitura de tráfego:")
        for lacuna in trafego.lacunas:
            linhas.append(f"- {lacuna}")
    linhas.append("")

    # ---------------- 3. Funil e métricas de funil ----------------
    linhas.append(f"## {TITULOS[2]}")
    linhas.append("")
    if ficha:
        linhas.append(f"- Preço: {_num(ficha.preco, prefixo='R$ ')}")
        linhas.append(f"- Preço original: {_num(ficha.preco_original, prefixo='R$ ')}")
        linhas.append(f"- Comissão: {_num(ficha.comissao, prefixo='R$ ')}")
        linhas.append(f"- Garantia: {_texto(ficha.garantia)}")
        linhas.append(f"- Urgência: {_texto(ficha.urgencia)}")
        linhas.append(f"- Prova social: {_texto(ficha.prova_social)}")
        linhas.append(f"- CNPJ: {_medido(ficha.cnpj, 'nenhum CNPJ visível no HTML')}")
        linhas.append(f"- Contatos: {_lista(ficha.contatos, _indisponivel('nenhum contato no HTML'), E_MEDIDO)}")
        linhas.append(f"- Checkout: {_medido(ficha.checkout, 'nenhum link de checkout no HTML')}")
        linhas.append("")
        linhas.append("Links de funil encontrados:")
        if ficha.links_funil:
            for link in ficha.links_funil:
                linhas.append(f"- {link.get('tipo', '')}: {link.get('url', '')} "
                              f"({link.get('rotulo', '') or 'sem rótulo'}) {E_MEDIDO}")
        else:
            linhas.append(f"- {INDISPONIVEL}")
        linhas.append("")
        linhas.append("Métricas de funil (visitas, clique, conversão): indisponível — "
                      "só existem no Gerenciador de Anúncios ou na analytics da plataforma.")
    else:
        linhas.append(INDISPONIVEL)
    linhas.append("")

    # ---------------- 4. Estimativas ----------------
    linhas.append(f"## {TITULOS[3]}")
    linhas.append("")
    if estim:
        linhas.append(f"- Ticket usado: {_num(estim.ticket, prefixo='R$ ')}")
        linhas.append(f"- Margem por venda: {_num(estim.margem_por_venda, prefixo='R$ ')}")
        linhas.append(f"- CPA de equilíbrio: {_num(estim.cpa_equilibrio, prefixo='R$ ')}")
        linhas.append(f"- ROAS de equilíbrio: {_num(estim.roas_equilibrio, casas=2)}")
        linhas.append(f"- CPA alvo: {_num(estim.cpa_alvo, prefixo='R$ ')}")
        linhas.append("")
        linhas.append("Conta:")
        for linha in estim.linhas:
            linhas.append(f"- {_rotular(linha, E_ESTIMADO)}")
        if estim.cenarios:
            linhas.append("")
            linhas.append("Cenários:")
            for cenario in estim.cenarios:
                linhas.append("")
                linhas.append(f"**{cenario.nome}**")
                for linha in cenario.linhas:
                    linhas.append(f"- {_rotular(linha, E_ESTIMADO)}")
        if estim.observacoes:
            linhas.append("")
            for nota in estim.observacoes:
                linhas.append(f"- {_rotular(nota, E_ESTIMADO)}")
    else:
        linhas.append(INDISPONIVEL)
    linhas.append("")

    # ---------------- 5. Análise técnica ----------------
    linhas.append(f"## {TITULOS[4]}")
    linhas.append("")
    if ficha:
        linhas.append(f"- Stack: {_lista(ficha.stack, _indisponivel('nenhuma plataforma reconhecida no HTML'), E_MEDIDO)}")
        linhas.append(f"- Pixels detectados: {_lista(ficha.pixels, _indisponivel('nenhum pixel no HTML'), E_MEDIDO)}")
        linhas.append(f"- Tags de marketing: {_lista(ficha.tags, _indisponivel('nenhuma tag no HTML'), E_MEDIDO)}")
        linhas.append(f"- UTMs observadas na URL: {_lista(ficha.utms, _indisponivel('a URL não traz UTM'), E_MEDIDO)}")
        linhas.append(f"- HTTP status: {ficha.status_http} {E_MEDIDO}")
        linhas.append(f"- URL final após redirecionamentos: {ficha.url_final}")
        linhas.append("")
        linhas.append(
            "Limitação registrada: pixels carregados por GTM ou por web pixel da plataforma "
            "podem não aparecer no HTML — confirme no Gerenciador de Anúncios."
        )
    else:
        linhas.append(INDISPONIVEL)
    linhas.append("")

    # ---------------- 6. Sinais de escala ----------------
    linhas.append(f"## {TITULOS[5]}")
    linhas.append("")
    sinais = trafego.sinais if trafego else (ficha.sinais_escala if ficha else [])
    if sinais:
        linhas.append("| sinal | o que indica | fonte |")
        linhas.append("| --- | --- | --- |")
        for sinal in sinais:
            linhas.append(
                f"| {sinal.get('sinal', '')} | {sinal.get('indica', '')} | "
                f"{_fonte_rotulada(str(sinal.get('fonte', '')))} |"
            )
    else:
        linhas.append(INDISPONIVEL)
    linhas.append("")

    # ---------------- 7. Pontos de atenção e risco ----------------
    linhas.append(f"## {TITULOS[6]}")
    linhas.append("")
    if veredito and veredito.revisao_risco:
        for risco in veredito.revisao_risco.riscos:
            linhas.append(f"- **{risco.nivel.upper()} — {risco.tipo}**: {risco.descricao}")
            if risco.o_que_verificar:
                linhas.append(f"  - o que verificar: {risco.o_que_verificar}")
        linhas.append("")
        linhas.append("O Revisor de Risco só avisa: nenhum achado bloqueia a análise.")
    else:
        linhas.append(INDISPONIVEL)

    red_team = resultado.risco
    if red_team:
        if red_team.riscos:
            linhas.append("")
            linhas.append("### RED TEAM — o que pode dar errado")
            linhas.append("")
            for risco in red_team.riscos:
                linhas.append(f"- **{risco.nivel.upper()} — {risco.tipo}**: {risco.descricao}")
                if risco.o_que_verificar:
                    linhas.append(f"  - o que verificar: {risco.o_que_verificar}")
        if red_team.fragilidades:
            linhas.append("")
            linhas.append("Fragilidades:")
            for item in red_team.fragilidades:
                linhas.append(f"- {item}")
        if red_team.invalidadores:
            linhas.append("")
            linhas.append("O que invalidaria o veredito:")
            for item in red_team.invalidadores:
                linhas.append(f"- {item}")
        if red_team.conclusao:
            linhas.append("")
            linhas.append(f"Conclusão do RED TEAM: {red_team.conclusao}")
        linhas.append("")
        linhas.append("O RED TEAM só avisa: nenhum achado bloqueia a análise nem o veredito.")

    if ficha and ficha.avisos_legais:
        linhas.append("")
        linhas.append("Avisos legais encontrados na página:")
        for aviso in ficha.avisos_legais:
            linhas.append(f"- {aviso}")
    if ficha and ficha.politicas:
        linhas.append("")
        linhas.append(f"Políticas citadas: {_lista(ficha.politicas)}")
    linhas.append("")

    # ---------------- 8. Como replicar ----------------
    linhas.append(f"## {TITULOS[7]}")
    linhas.append("")
    estrategia = resultado.estrategia
    if estrategia:
        linhas.append("Prazos, quantidades e percentuais do plano são o protocolo de teste (hipótese), não dados "
                      "medidos. Valores em dinheiro trazem a origem.")
        linhas.append("")
        for linha in estrategia.para_relatorio():
            etiqueta = E_INFORMADO if "bolso" in linha.lower() else E_ESTIMADO
            linhas.append(_rotular(linha, etiqueta) if "R$" in linha else linha)
    elif resultado.plano_replicacao:
        for passo in resultado.plano_replicacao:
            linhas.append(f"- {passo}")
    else:
        linhas.append(INDISPONIVEL)
    linhas.append("")

    # Material original: só aparece quando o botão de gerar foi confirmado.
    decisao = resultado.material_decisao
    material = resultado.material
    if decisao:
        linhas.append("### Material original")
        linhas.append("")
        if material is not None and material.ok:
            linhas.extend(material.para_relatorio())
        else:
            linhas.append(f"- {decisao.get('motivo', INDISPONIVEL)}")
            if decisao.get("perguntou"):
                linhas.append(
                    "- O dono precisa confirmar o botão de gerar para o material ser "
                    "produzido. Com a confirmação, o material sai ORIGINAL: mesmo gancho "
                    "e ângulo, com copy reescrita — sem reuso de material de terceiro."
                )
    linhas.append("")

    # ---------------- 9. Orçamento de teste ----------------
    linhas.append(f"## {TITULOS[8]}")
    linhas.append("")
    if orcam:
        linhas.append(f"- Gasto por criativo até decidir: {_num(orcam.gasto_por_criativo, prefixo='R$ ')}")
        linhas.append(f"- Orçamento bruto: {_num(orcam.orcamento_bruto, prefixo='R$ ')}")
        linhas.append(f"- Faixa mínima: {_num(orcam.orcamento_minimo, prefixo='R$ ')}")
        linhas.append(f"- Recomendado: {_num(orcam.orcamento_recomendado, prefixo='R$ ')}")
        linhas.append(f"- Teto do bolso: {_num(orcam.teto, prefixo='R$ ')}")
        linhas.append("")
        linhas.append("Conta:")
        for linha in orcam.linhas:
            linhas.append(f"- {_rotular(linha, E_ESTIMADO)}")
        if orcam.observacoes:
            linhas.append("")
            for nota in orcam.observacoes:
                linhas.append(f"- {_rotular(nota, E_ESTIMADO)}")
    else:
        linhas.append(INDISPONIVEL)
    linhas.append("")

    # ---------------- 10. Fontes e limitações ----------------
    linhas.append(f"## {TITULOS[9]}")
    linhas.append("")
    linhas.append("### Como cada fonte foi acessada")
    linhas.append("")
    extra = [
        f"- Oferta (página pública): {comando.url} — GET direto do fetcher local, "
        "somente http/https, com bloqueio de endereços internos em cada redirecionamento."
    ]
    entrada = resultado.entrada
    if entrada is not None:
        linhas.extend(entrada.linhas_acesso(extra=extra))
    else:
        linhas.extend(extra)
        linhas.append(
            "- Fontes de ofertas: indisponível — a configuração de fontes não foi carregada."
        )
    if comando.observacoes:
        linhas.append(f"- Observações do dono: {comando.observacoes}")
    linhas.append("")
    linhas.append("### Limitações")
    linhas.append("")
    limitacoes = list(ficha.limitacoes) if ficha else []
    limitacoes.append(
        "Pixels carregados por GTM ou por web pixel da plataforma podem não aparecer no HTML."
    )
    limitacoes.append(
        "Números de campanha (anúncios ativos, dias no ar, versões) exigem a conta do dono."
    )
    limitacoes.append(
        "CTR, CVR e CPM usados nas estimativas são premissas iniciais, não fatos medidos."
    )
    limitacoes.append(
        "Sem ferramenta de busca nesta versão, as táticas do plano de replicação são hipóteses."
    )
    if entrada is not None and entrada.fontes.erros:
        limitacoes.extend(entrada.fontes.erros)
    if entrada is not None and entrada.inbox.erros:
        limitacoes.extend(entrada.inbox.erros)
    for limite in limitacoes:
        linhas.append(f"- {limite}")
    linhas.append("")

    return linhas


class GeradorRelatorioNSI:
    """Grava o relatório em ``reports_dir / "ofertas"``."""

    def __init__(self, reports_dir: Path | str) -> None:
        self.reports_dir = Path(reports_dir)
        self.pasta = self.reports_dir / SUBDIR

    def gerar(self, resultado: ResultadoPipeline) -> RelatorioNSI:
        """Gera o Markdown e o JSON. Devolve os caminhos gravados."""

        self.pasta.mkdir(parents=True, exist_ok=True)
        hoje = date.today().isoformat()
        dominio = _dominio(resultado.comando.url)
        base = f"{dominio}_{hoje}"

        cabecalho = [
            f"# Análise de oferta — {resultado.ficha.nome.valor if resultado.ficha and resultado.ficha.nome.disponivel else dominio}",            "",
            f"Gerado em {datetime.now(timezone.utc).isoformat()} pelo agente NSI (local, sem envio de dados).",
            "",
        ]
        corpo = _gerar_secoes(resultado)
        markdown = "\n".join(cabecalho + corpo).rstrip() + "\n"

        dados = {
            "agente": "NSI",
            "gerado_em": datetime.now(timezone.utc).isoformat(),
            "comando": resultado.comando.to_dict(),
            "secoes": list(TITULOS),
            "resultado": resultado.to_dict(),
        }

        caminho_md = self.pasta / f"{base}.md"
        caminho_json = self.pasta / f"{base}.json"
        caminho_md.write_text(markdown, encoding="utf-8")
        caminho_json.write_text(
            json.dumps(dados, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
        logger.info("Relatório NSI gravado: %s", caminho_md)
        return RelatorioNSI(
            caminho_md=caminho_md,
            caminho_json=caminho_json,
            markdown=markdown,
            dados=dados,
            secoes=list(TITULOS),
        )
