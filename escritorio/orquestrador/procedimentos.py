"""Procedimentos de marketing (sem IA, só regras e contas — nunca inventam número).

Inspirados nas skills do **goose-skills** (https://github.com/gooseworks-ai/goose-skills,
GooseWorks, licença MIT), adaptadas em português para o escritório:

* ``checar_promessas``  ← claims-gate + ad-policy-check: tipo de promessa, risco e o
  que fazer (manter, reescrever, cortar), mais as regras de anúncio da Meta/TikTok.
* ``calcular_margem``   ← email-lifecycle-offer-math: conta com a fórmula à mostra;
  margem desconhecida nunca é chamada de "dá lucro".
* ``conta_campanha``    ← plan-campaign-goal-chain: a meta cabe no orçamento? cada número
  com a origem (dado da oferta, você informou, suposição) e 3 cenários.
* ``leitura_semanal``   ← analyze-performance (rank-and-read): ranking por anúncio com
  gasto mínimo antes de eleger vencedor; o que escalar, pausar e testar.

Não é aconselhamento jurídico: políticas mudam, confirme na página oficial da plataforma.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

AVISO_LEGAL = "Não é aconselhamento jurídico; confirme na política atual da plataforma."


# ===================================================================== 1. promessas e política

@dataclass(frozen=True)
class Regra:
    tipo: str
    risco: str            # alto | medio | baixo
    padrao: re.Pattern[str]
    o_que_fazer: str


def _r(p: str) -> re.Pattern[str]:
    return re.compile(p, re.IGNORECASE)


REGRAS: tuple[Regra, ...] = (
    Regra("saúde / cura", "alto",
          _r(r"\b(cura[rs]?|curou|trata[rs]?|tratamento|remédio|elimina(r)? (a )?(gordura|dor|ansiedade)|"
             r"acaba(r)? com (a |o )?(dor|ansiedade|diabetes|depressão|insônia)|sem efeitos? colatera)"),
          "Promessa de saúde só com registro/estudo. Troque por como a pessoa usa, sem prometer resultado."),
    Regra("emagrecimento com prazo", "alto",
          _r(r"(perca|perder|eliminar?|secar?)\s+\d+\s*(kg|quilos)|emagre\w*\s+(rápido|em \d+)|barriga zero"),
          "Meta e TikTok barram perda de peso com prazo ou número. Fale da rotina, não do resultado."),
    Regra("dinheiro garantido", "alto",
          _r(r"(renda|lucro|retorno|ganho)s?\s+garantid\w*|dinheiro fácil|fique rico|sem risco|"
             r"ganhe\s+(r\$\s*)?\d+[\d.,]*\s*(por|/)\s*(dia|semana|mês)|independência financeira em"),
          "Ganho garantido é proibido. Mostre o método e diga que resultado varia."),
    Regra("atributo pessoal (Meta)", "alto",
          _r(r"\b(você|vc)\s+(é|está|esta|tem|sofre|anda|vive)\b[^.?!]{0,40}\b(gord|obes|acima do peso|endivid|"
             r"calv|depress|ansios|diabét|diabet|acne|espinha|solteir|pobre|quebrad|falid|desempregad)"),
          "A Meta reprova dizer que a pessoa TEM uma condição. Use situação: 'para quem quer…'."),
    Regra("antes e depois", "alto", _r(r"antes\s*(e|/|x)\s*depois"),
          "Antes/depois de corpo ou pele costuma ser reprovado. Mostre rotina antiga x nova, sem rosto/corpo."),
    Regra("certificação / clínico", "alto",
          _r(r"clinicamente (comprovad|testad)|cientificamente comprovad|aprovado pela anvisa|dermatologicamente"),
          "Precisa do estudo/certificado com data. Sem ele, corte."),
    Regra("garantia absoluta", "medio",
          _r(r"\b(garantid[oa]s?|100\s*%\s*(garantid|eficaz|seguro)|sem esforço|resultado imediato|"
             r"para sempre|nunca mais|em \d+ dias?)\b"),
          "Resultado absoluto ou com prazo precisa de prova. Use 'pode ajudar' ou tire o prazo."),
    Regra("superlativo / comparação", "medio",
          _r(r"\b(o|a) (melhor|único|única)\b|\bn[ºo°]\s*1\b|número 1|mais vendid|melhor do (brasil|mundo)|"
             r"primeir[oa] do (brasil|mundo)"),
          "'O melhor', 'nº 1', 'o único' precisam de ranking/teste com fonte. Troque por um fato do produto."),
    Regra("depoimento / prova social", "medio",
          _r(r"depoimento|clientes? (dizem|aprovam)|mais de \d+[\d.]*\s*(alunos|clientes|vendas|pessoas)|"
             r"\d+[\d.]*\s*(alunos|clientes) satisfeit"),
          "Depoimento e número de clientes precisam de fonte e autorização; não podem sugerir resultado típico."),
    Regra("urgência", "medio",
          _r(r"últimas? (vagas|unidades|horas)|só hoje|acaba (hoje|em \d+)|corre que|oferta relâmpago"),
          "Urgência só se for verdade, com data de fim real na página."),
    Regra("original / oficial", "medio", _r(r"\b(original|oficial|autêntic[oa]|genuín[oa])\b"),
          "Só diga 'original/oficial' com confirmação do fabricante."),
    Regra("interface falsa", "alto",
          _r(r"clique no play|você tem uma nova mensagem|notificação|curtiu sua foto|▶"),
          "Botão de play, notificação ou mensagem falsa é reprovado em todas as plataformas."),
    Regra("número sem fonte", "baixo", _r(r"\d+[\d.,]*\s*%|r\$\s*\d[\d.,]*"),
          "Confirme que esse número está nos dados da oferta e bate com a página."),
)


@dataclass
class Alerta:
    linha: int
    trecho: str
    tipo: str
    risco: str
    o_que_fazer: str


@dataclass
class Checagem:
    alertas: list[Alerta] = field(default_factory=list)

    @property
    def veredito(self) -> str:
        if any(a.risco == "alto" for a in self.alertas):
            return "NÃO PUBLICAR COMO ESTÁ"
        if sum(a.risco == "medio" for a in self.alertas) >= 1:
            return "AJUSTAR ANTES"
        return "PODE SEGUIR"

    def texto(self, limite: int = 8) -> str:
        if not self.alertas:
            return f"Veredito: PODE SEGUIR. Nenhuma promessa arriscada encontrada. {AVISO_LEGAL}"
        ordem = {"alto": 0, "medio": 1, "baixo": 2}
        linhas = [f"Veredito: {self.veredito} ({len(self.alertas)} alerta(s))."]
        for a in sorted(self.alertas, key=lambda x: (ordem[x.risco], x.linha))[:limite]:
            linhas.append(f"[{a.risco}] linha {a.linha}: \"{a.trecho}\" → {a.tipo}. {a.o_que_fazer}")
        linhas.append(AVISO_LEGAL)
        return "\n".join(linhas)


def checar_promessas(texto: str) -> Checagem:
    resultado = Checagem()
    ordem = {"alto": 0, "medio": 1, "baixo": 2}
    for n, linha in enumerate(texto.splitlines(), 1):
        ocupados: list[tuple[int, int]] = []   # trechos já marcados por uma regra mais grave
        for regra in sorted(REGRAS, key=lambda r: ordem[r.risco]):
            m = regra.padrao.search(linha)
            if not m:
                continue
            if any(m.start() < fim and ini < m.end() for ini, fim in ocupados):
                continue  # mesma palavra já tem alerta mais grave
            ocupados.append((m.start(), m.end()))
            resultado.alertas.append(Alerta(n, m.group(0).strip(), regra.tipo, regra.risco, regra.o_que_fazer))
        letras = [c for c in linha if c.isalpha()]
        if len(letras) >= 12 and sum(c.isupper() for c in letras) / len(letras) > 0.7:
            resultado.alertas.append(Alerta(n, linha.strip()[:30], "caixa alta", "baixo",
                                            "Texto todo em maiúsculas parece grito e piora a entrega. Use normal."))
    return resultado


# ===================================================================== 2. margem

def _brl(v: float) -> str:
    return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _dec(v: float, casas: int = 1) -> str:
    """Número decimal no formato brasileiro (só o número, nunca a frase inteira)."""
    return f"{v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _pct(v: float) -> str:
    return f"{v:.1f}%".replace(".", ",")


@dataclass
class Margem:
    linhas: list[str]
    lucro_antes_anuncio: float | None
    cpa_maximo: float | None
    roas_minimo: float | None
    lucro_por_venda: float | None
    modo: str

    def texto(self) -> str:
        return "\n".join(self.linhas)


def calcular_margem(*, preco: float | None = None, custo: float | None = None, frete: float = 0.0,
                    taxa_plataforma: float = 0.0, taxa_pagamento: float = 0.0, imposto: float = 0.0,
                    cpa: float | None = None, comissao: float | None = None) -> Margem:
    """Afiliado (comissão) ou produto próprio (preço − custos). Percentuais em % do preço."""
    if comissao is not None and custo is None:
        linhas = ["Modo afiliado (você recebe a comissão):", f"Comissão por venda: {_brl(comissao)}"]
        cpa_max = comissao
        roas_min = (preco / comissao) if preco and comissao else None
        linhas.append(f"CPA máximo para empatar: {_brl(cpa_max)} (= comissão)")
        if roas_min:
            linhas.append(f"ROAS mínimo no Gerenciador (valor da compra = preço {_brl(preco)}): "
                          f"{_dec(roas_min, 2)} (= preço ÷ comissão)")
        lucro = None
        if cpa is not None:
            lucro = comissao - cpa
            linhas.append(f"Com CPA de {_brl(cpa)}: {'lucro' if lucro >= 0 else 'prejuízo'} de {_brl(abs(lucro))} por venda")
        return Margem(linhas, comissao, cpa_max, roas_min, lucro, "afiliado")

    if preco is None:
        return Margem(["Informe o preço (preco=) ou a comissão (comissao=)."], None, None, None, None, "incompleto")
    if custo is None:
        return Margem([f"Preço: {_brl(preco)}", "Custo do produto: desconhecido — não dá para dizer se há lucro.",
                       "Informe custo= (e frete, taxas, imposto se houver)."], None, None, None, None, "incompleto")
    taxas = preco * (taxa_plataforma + taxa_pagamento + imposto) / 100
    lucro = preco - custo - frete - taxas
    linhas = [
        "Modo produto próprio:",
        f"Preço {_brl(preco)} − custo {_brl(custo)} − frete {_brl(frete)} − taxas/impostos {_brl(taxas)} "
        f"({_pct(taxa_plataforma)} plataforma + {_pct(taxa_pagamento)} pagamento + {_pct(imposto)} imposto)",
        f"Margem antes do anúncio: {_brl(lucro)} ({_pct(lucro / preco * 100)} do preço)",
    ]
    cpa_max = max(0.0, lucro)
    roas_min = (preco / lucro) if lucro > 0 else None
    linhas.append(f"CPA máximo para empatar: {_brl(cpa_max)}")
    if roas_min:
        linhas.append(f"ROAS mínimo para empatar: {_dec(roas_min, 2)}")
    else:
        linhas.append("Sem margem antes do anúncio: qualquer anúncio dá prejuízo. Reveja preço ou custos.")
    final = None
    if cpa is not None:
        final = lucro - cpa
        linhas.append(f"Com CPA de {_brl(cpa)}: {'lucro' if final >= 0 else 'prejuízo'} de {_brl(abs(final))} por venda")
    return Margem(linhas, lucro, cpa_max, roas_min, final, "produto")


def margem_da_oferta(oferta: dict[str, Any] | None) -> Margem | None:
    """Conta automática com os dados que a oferta tem (afiliado: preço e comissão)."""
    if not oferta or oferta.get("commission") in (None, "", 0):
        return None
    return calcular_margem(preco=float(oferta.get("price") or 0) or None, comissao=float(oferta["commission"]))


# ===================================================================== 3. conta da campanha

@dataclass
class ContaCampanha:
    linhas: list[str]
    vendas_esperadas: float
    lucro_esperado: float | None
    cabe: bool | None

    def texto(self) -> str:
        return "\n".join(self.linhas)


def conta_campanha(*, orcamento: float, cpa: float | None = None, lucro_por_venda: float | None = None,
                   meta_vendas: float | None = None, origem_cpa: str = "você informou",
                   origem_lucro: str = "dado da oferta") -> ContaCampanha:
    linhas = [f"Orçamento: {_brl(orcamento)} (você informou)"]
    suposto = cpa is None
    if suposto:
        cpa = lucro_por_venda if lucro_por_venda else 50.0
        origem_cpa = "suposição: CPA igual ao lucro por venda" if lucro_por_venda else "suposição: CPA de R$ 50"
    linhas.append(f"CPA esperado: {_brl(cpa)} ({origem_cpa})")
    if lucro_por_venda is not None:
        linhas.append(f"Lucro por venda antes do anúncio: {_brl(lucro_por_venda)} ({origem_lucro})")
    cenarios = (("conservador", cpa * 1.3), ("esperado", cpa), ("otimista", cpa * 0.8))
    esperado_vendas, esperado_lucro = 0.0, None
    for nome, c in cenarios:
        vendas = orcamento / c if c else 0.0
        texto = f"{nome}: CPA {_brl(c)} → {_dec(vendas)} venda(s)"
        if lucro_por_venda is not None:
            resultado = vendas * lucro_por_venda - orcamento
            texto += f", {'lucro' if resultado >= 0 else 'prejuízo'} de {_brl(abs(resultado))}"
            if nome == "esperado":
                esperado_lucro = resultado
        if nome == "esperado":
            esperado_vendas = vendas
        linhas.append(texto)
    cabe = None
    if meta_vendas:
        cpa_implicito = orcamento / meta_vendas
        cabe = cpa_implicito >= cpa
        linhas.append(f"Meta: {meta_vendas:g} venda(s) → precisa de CPA até {_brl(cpa_implicito)} "
                      f"({'cabe no esperado' if cabe else 'NÃO cabe no esperado'})")
        if not cabe:
            falta = meta_vendas * cpa - orcamento
            linhas.append(f"Para a meta: mais {_brl(falta)} de orçamento, ou mais tempo, ou meta menor "
                          f"({_dec(esperado_vendas)} venda(s) cabem hoje).")
    if lucro_por_venda is None:
        linhas.append("Lucro por venda desconhecido: não dá para dizer se a campanha paga a si mesma.")
    if suposto:
        linhas.append("Atenção: o CPA é uma suposição. Depois do primeiro teste, troque pelo CPA real.")
    return ContaCampanha(linhas, esperado_vendas, esperado_lucro, cabe)


# ===================================================================== 4. leitura semanal

GASTO_MINIMO_MULT = 3.0   # só julga um anúncio depois de gastar 3× o CPA alvo


@dataclass
class LinhaAnuncio:
    anuncio: str
    gasto: float = 0.0
    impressoes: int = 0
    cliques: int = 0
    compras: int = 0
    receita: float = 0.0

    @property
    def cpa(self) -> float | None:
        return self.gasto / self.compras if self.compras else None

    @property
    def roas(self) -> float | None:
        return self.receita / self.gasto if self.gasto else None

    @property
    def ctr(self) -> float | None:
        return self.cliques / self.impressoes if self.impressoes else None


def leitura_semanal(metricas: Iterable[Any], *, cpa_alvo: float = 50.0, roas_alvo: float = 2.0,
                    agora: datetime | None = None) -> dict[str, Any]:
    agora = agora or datetime.now(timezone.utc)
    inicio = agora - timedelta(days=7)
    por_anuncio: dict[str, LinhaAnuncio] = defaultdict(lambda: LinhaAnuncio(""))
    for m in metricas:
        data = m.data if m.data.tzinfo else m.data.replace(tzinfo=timezone.utc)
        if data < inicio:
            continue
        nome = m.anuncio or m.conjunto or m.campanha or "sem nome"
        linha = por_anuncio[nome]
        linha.anuncio = nome
        linha.gasto += m.gasto
        linha.impressoes += m.impressoes
        linha.cliques += m.cliques
        linha.compras += m.compras
        linha.receita += m.receita
    gate = cpa_alvo * GASTO_MINIMO_MULT
    escalar, pausar, cedo, manter = [], [], [], []
    for a in sorted(por_anuncio.values(), key=lambda x: -x.gasto):
        if a.gasto < gate:
            cedo.append(a)
        elif a.roas is not None and a.roas >= roas_alvo:
            escalar.append(a)
        elif (a.roas or 0) < roas_alvo * 0.7 or (a.cpa is not None and a.cpa > cpa_alvo * 1.5) or not a.compras:
            pausar.append(a)
        else:
            manter.append(a)
    gasto = sum(a.gasto for a in por_anuncio.values())
    receita = sum(a.receita for a in por_anuncio.values())
    compras = sum(a.compras for a in por_anuncio.values())

    def desc(a: LinhaAnuncio) -> str:
        roas = _dec(a.roas, 2) if a.roas is not None else "—"
        cpa = _brl(a.cpa) if a.cpa is not None else "—"
        return f"{a.anuncio}: gasto {_brl(a.gasto)}, {a.compras} compra(s), CPA {cpa}, ROAS {roas}"

    linhas = [f"Últimos 7 dias: gasto {_brl(gasto)}, {compras} compra(s), receita {_brl(receita)}"
              + (f", ROAS {_dec(receita / gasto, 2)}" if gasto else "")]
    if not por_anuncio:
        linhas = ["Sem métricas nos últimos 7 dias. Importe o CSV do Gerenciador de Anúncios: /importar <arquivo>."]
    for titulo, grupo in (("ESCALAR (+20% no orçamento)", escalar), ("PAUSAR", pausar),
                          ("MANTER e observar", manter), (f"CEDO DEMAIS (gastou menos de {_brl(gate)})", cedo)):
        if grupo:
            linhas.append(titulo + ":")
            linhas += [f"- {desc(a)}" for a in grupo[:5]]
    proximos = []
    if escalar:
        proximos.append(f"Fazer variações do vencedor \"{escalar[0].anuncio}\" (mesmo ângulo, gancho novo).")
    if pausar:
        proximos.append(f"Pausar {len(pausar)} anúncio(s) e liberar o orçamento.")
    if cedo:
        proximos.append(f"Deixar {len(cedo)} anúncio(s) rodar até gastar {_brl(gate)} antes de decidir.")
    if por_anuncio and not escalar:
        proximos.append("Nenhum vencedor ainda: não escalar nada esta semana.")
    if proximos:
        linhas.append("PRÓXIMOS PASSOS:")
        linhas += [f"- {p}" for p in proximos]
    linhas.append(f"Regras: CPA alvo {_brl(cpa_alvo)}, ROAS alvo {_dec(roas_alvo, 1)}, só julga após gastar "
                  f"{GASTO_MINIMO_MULT:g}× o CPA alvo.")
    return {"texto": "\n".join(linhas), "escalar": escalar, "pausar": pausar, "cedo": cedo, "manter": manter,
            "gasto": gasto, "receita": receita, "compras": compras}


# ===================================================================== comandos

def _valores(texto: str) -> dict[str, float]:
    """'preco=97 custo=30,5 taxa=12%' → {'preco': 97.0, 'custo': 30.5, 'taxa': 12.0}."""
    vals: dict[str, float] = {}
    for chave, valor in re.findall(r"(\w+)\s*=\s*R?\$?\s*([\d.,]+)%?", texto, re.IGNORECASE):
        v = valor
        if "," in v:
            v = v.replace(".", "").replace(",", ".")
        try:
            vals[chave.lower()] = float(v)
        except ValueError:
            continue
    return vals


ALIASES = {"preço": "preco", "price": "preco", "plataforma": "taxa", "pagto": "pagamento", "comissão": "comissao"}

USO_PROCEDIMENTOS = ("Procedimentos: /checar <texto do anúncio> · /margem preco=97 custo=30 frete=15 taxa=12 "
                     "pagamento=5 imposto=6 cpa=25 (ou só /margem: usa a melhor oferta) · "
                     "/campanha orcamento=150 cpa=30 meta=5 · /semanal")


def interpretar_procedimento(texto: str) -> tuple[str, Any] | str | None:
    partes = texto.strip().split(maxsplit=1)
    if not partes:
        return None
    cmd, resto = partes[0].lower(), (partes[1] if len(partes) > 1 else "")
    if cmd == "/checar":
        return ("checar", resto) if resto.strip() else "Cole o texto: /checar <texto do anúncio>"
    if cmd in ("/margem", "/campanha"):
        vals = {ALIASES.get(k, k): v for k, v in _valores(resto).items()}
        return (cmd[1:], vals)
    if cmd == "/semanal":
        return ("semanal", None)
    return None
