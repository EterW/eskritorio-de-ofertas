"""Squads: equipes de agentes que trabalham em sequência e PARAM para pedir aprovação.

Ideia do **opensquad** (https://github.com/renatoasse/opensquad, MIT): você descreve
o que quer, o **Arquiteto** monta o squad (quem faz o quê, em que ordem e onde para),
você aprova o desenho e o squad roda etapa por etapa. Em cada **checkpoint** ele
espera você aprovar, pedir ajuste (refazer) ou parar. Nada passa de um checkpoint
sem você.

Aqui o squad roda dentro do escritório: cada etapa é feita por um funcionário de
verdade (se o RH contratou alguém da área, ele tem prioridade), com um manual de
boas práticas, usando a IA escolhida no painel. Uma trava corta linhas com
dinheiro ou porcentagem que não estão nos dados.

Lógica pura: quem executa a IA e grava arquivos é o orquestrador.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from .manuais import REGRAS_GERAIS, manual
from .procedimentos import _valores, checar_promessas, conta_campanha, margem_da_oferta

ESTADOS = ("aguardando_design", "rodando", "aguardando_aprovacao", "concluido", "parado", "erro")
MAX_SQUADS = 10


@dataclass
class Etapa:
    id: str
    titulo: str
    tipo: str = "trabalho"            # trabalho | checkpoint
    agente: str = ""                  # quem faz (trabalho)
    manual: str = ""
    instrucao: str = ""
    estado: str = "pendente"          # pendente | rodando | feita | aguardando | erro
    saida: str = ""
    removidas: int = 0                # linhas cortadas pela trava de números


@dataclass
class Squad:
    id: str
    nome: str
    modelo: str
    pedido: str
    etapas: list[Etapa]
    estado: str = "aguardando_design"
    indice: int = 0
    comentarios: list[str] = field(default_factory=list)
    motivo: str = ""
    criado_em: str = field(default_factory=lambda: datetime.now().strftime("%d/%m %H:%M"))
    arquivo: str = ""

    def etapa_atual(self) -> Etapa | None:
        return self.etapas[self.indice] if 0 <= self.indice < len(self.etapas) else None

    def pergunta(self) -> str:
        if self.estado == "aguardando_design":
            return "Aprovar o desenho do squad antes de começar?"
        e = self.etapa_atual()
        return e.titulo if (self.estado == "aguardando_aprovacao" and e) else ""

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "etapas": [asdict(e) for e in self.etapas]}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Squad:
        etapas = [Etapa(**e) for e in d.get("etapas", [])]
        campos = {k: v for k, v in d.items() if k in cls.__dataclass_fields__ and k != "etapas"}
        return cls(etapas=etapas, **campos)


# ===================================================================== modelos

def _t(eid: str, titulo: str, agentes: tuple[str, ...], man: str, instrucao: str) -> dict[str, Any]:
    return {"id": eid, "titulo": titulo, "tipo": "trabalho", "agentes": agentes, "manual": man, "instrucao": instrucao}


def _c(eid: str, titulo: str) -> dict[str, Any]:
    return {"id": eid, "titulo": titulo, "tipo": "checkpoint"}


@dataclass(frozen=True)
class Modelo:
    id: str
    nome: str
    palavras: tuple[str, ...]
    etapas: tuple[dict[str, Any], ...]


MODELOS: dict[str, Modelo] = {m.id: m for m in (
    Modelo("anuncios", "Anúncios para a oferta", ("anúncio", "anuncio", "criativo", "copy", "ads", "gancho"), (
        _t("pesquisa", "Pesquisar público e promessa", ("trend_researcher", "tendencias"), "pesquisa",
           "Quem compra esta oferta, qual a dor principal, 3 objeções e quais promessas os dados sustentam."),
        _t("angulos", "Propor 3 ângulos", ("creative_strategist", "professor"), "estrategia",
           "Proponha 3 ângulos: dor, curiosidade e demonstração. Cada um com um gancho de uma linha."),
        _c("escolha", "Escolha o ângulo (ou peça ajuste)"),
        _t("copy", "Escrever os anúncios", ("tiktok_strategist", "creative_strategist", "clonador"), "copywriting",
           "Escreva 3 anúncios curtos (Meta/TikTok/Instagram) no ângulo aprovado: gancho, texto, CTA e hashtags."),
        _t("revisao", "Revisar promessas e políticas", ("reality_checker", "compliance"), "revisao",
           "Revise os anúncios: corte promessa sem prova e risco de bloqueio. Entregue a versão final."),
        _c("final", "Aprovar a versão final"),
    )),
    Modelo("pesquisa", "Validar uma oferta", ("pesquis", "validar", "valida", "vale a pena", "analis", "produto"), (
        _t("sinais", "Resumir os sinais da oferta", ("trend_researcher", "minerador"), "pesquisa",
           "Resuma os sinais desta oferta: o que os dados mostram e o que é só hipótese."),
        _t("riscos", "Riscos e sinais de golpe", ("reality_checker", "verificador"), "revisao",
           "Liste riscos: página, promessa, reputação, saturação, prazo de entrega. Diga o que confirmar antes."),
        _t("margem", "Margem e custo do teste", ("pricing_analyst", "numeros"), "dados",
           "Com os números que existem, mostre margem e o que custaria um teste pequeno. Diga o que falta."),
        _c("decisao", "Decidir: testar, testar pequeno ou descartar"),
    )),
    Modelo("conteudo", "Conteúdo orgânico (Reels/TikTok/Shorts)",
           ("reels", "tiktok", "shorts", "post", "conteúdo", "conteudo", "orgânico", "organico", "carrossel", "vídeo",
            "video"), (
        _t("pauta", "Levantar pautas", ("trend_researcher", "tendencias"), "pesquisa",
           "Sugira 5 pautas de vídeo curto sobre a oferta/nicho, cada uma com o porquê."),
        _c("escolha", "Escolha as pautas (ou peça outras)"),
        _t("roteiros", "Roteirizar os vídeos", ("tiktok_strategist", "instagram_curator", "clonador"), "reels_shorts",
           "Escreva 3 roteiros curtos para as pautas aprovadas, cena a cena, com gancho e CTA."),
        _t("revisao", "Revisar", ("reality_checker", "compliance"), "revisao",
           "Revise os roteiros: promessas, claims e risco de bloqueio. Entregue a versão final."),
        _c("final", "Aprovar os roteiros"),
    )),
    Modelo("campanha", "Plano de campanha",
           ("campanha", "orçamento", "orcamento", "verba", "tráfego", "trafego", "plano de mídia", "meta de vendas"), (
        _t("economia", "A meta cabe no orçamento?", ("pricing_analyst", "numeros"), "dados",
           "Explique a CONTA AUTOMÁTICA em linguagem simples: quantas vendas cabem, lucro ou prejuízo e se a meta cabe."),
        _t("canais", "Escolher canais", ("paid_social", "professor"), "campanha",
           "Para cada canal (Meta, TikTok, Google, orgânico, WhatsApp) marque RODAR, TESTAR, DEPOIS ou NÃO, com o motivo."),
        _c("ok_canais", "Aprovar canais e orçamento"),
        _t("testes", "Plano de testes", ("growth_hacker", "media_auditor", "professor"), "campanha",
           "Divida o orçamento em testes: o que testar, quanto gastar em cada um, o que medir e quando decidir."),
        _c("final", "Aprovar o plano de campanha"),
    )),
    Modelo("lancamento", "Mensagens de lançamento (WhatsApp e e-mail)",
           ("whatsapp", "lançamento", "lancamento", "email", "e-mail", "sequência", "sequencia", "mensagem"), (
        _t("plano", "Planejar a sequência", ("offer_strategist", "professor"), "estrategia",
           "Monte o plano: quantas mensagens, em que dias, objetivo de cada uma."),
        _c("plano_ok", "Aprovar o plano"),
        _t("mensagens", "Escrever as mensagens", ("email_strategist", "clonador"), "whatsapp",
           "Escreva as mensagens de WhatsApp e os e-mails do plano aprovado."),
        _t("revisao", "Revisar", ("reality_checker", "compliance"), "revisao",
           "Revise: urgência falsa, promessa sem prova, tom. Entregue a versão final."),
        _c("final", "Aprovar as mensagens"),
    )),
)}


# ===================================================================== Arquiteto

def escolher_modelo(pedido: str) -> Modelo:
    """O Arquiteto lê o pedido e escolhe o modelo com mais palavras-chave (padrão: anúncios)."""
    texto = pedido.lower()
    pontos = {mid: sum(texto.count(p) for p in m.palavras) for mid, m in MODELOS.items()}
    melhor = max(pontos, key=lambda k: pontos[k])
    return MODELOS[melhor] if pontos[melhor] > 0 else MODELOS["anuncios"]


def montar_squad(pedido: str, presentes: Iterable[str], modelo: Modelo | None = None) -> Squad:
    """Monta o squad: cada etapa vai para o primeiro funcionário da lista que está no escritório."""
    modelo = modelo or escolher_modelo(pedido)
    presentes = list(presentes)
    etapas: list[Etapa] = []
    for e in modelo.etapas:
        if e["tipo"] == "checkpoint":
            etapas.append(Etapa(e["id"], e["titulo"], tipo="checkpoint"))
            continue
        agente = next((a for a in e["agentes"] if a in presentes), e["agentes"][-1])
        etapas.append(Etapa(e["id"], e["titulo"], agente=agente, manual=e["manual"], instrucao=e["instrucao"]))
    return Squad(id=uuid.uuid4().hex[:6], nome=modelo.nome, modelo=modelo.id, pedido=pedido.strip(), etapas=etapas)


def desenho(squad: Squad, nome_de: Callable[[str], str]) -> str:
    linhas = [f"Squad \"{squad.nome}\" para: {squad.pedido or 'a melhor oferta'}"]
    for i, e in enumerate(squad.etapas, 1):
        if e.tipo == "checkpoint":
            linhas.append(f"{i}. PARA e pergunta a você: {e.titulo}")
        else:
            linhas.append(f"{i}. {nome_de(e.agente)} · {e.titulo}")
    return "\n".join(linhas)


# ===================================================================== trava de números

_NUMERO = re.compile(r"\d+(?:[.,]\d+)?")
# O que pode ser invenção: valor em R$, porcentagem ou número com 2+ dígitos.
# Numeração de lista ("3.") e números de um dígito ficam livres.
_SUSPEITOS = re.compile(r"R\$\s*(\d+(?:[.,]\d+)*)|(\d+(?:[.,]\d+)?)\s*%|(?<![\d.,])(\d{2,}(?:[.,]\d+)?)(?![\d])")
_LISTA = re.compile(r"^\s*\d+[.)]\s+")


def numeros_suspeitos(linha: str) -> set[str]:
    sem_lista = _LISTA.sub("", linha)
    achados: set[str] = set()
    for m in _SUSPEITOS.finditer(sem_lista):
        valor = next(g for g in m.groups() if g)
        achados.add(valor.replace(".", "").replace(",", ".") if m.group(1) and "," in valor else valor.replace(",", "."))
    return achados


def filtrar_numeros(texto: str, permitidos: set[str]) -> tuple[str, int]:
    """Remove linhas com dinheiro, porcentagem ou número de 2+ dígitos que não esteja nos dados."""
    normal = {p.replace(",", ".") for p in permitidos}
    saida, removidas = [], 0
    for linha in texto.splitlines():
        if not numeros_suspeitos(linha) <= normal:
            removidas += 1
            continue
        saida.append(linha)
    return "\n".join(saida).strip(), removidas


# ===================================================================== motor

Executor = Callable[[str, str], Awaitable[str | None]]


def contexto_texto(oferta: dict[str, Any] | None) -> str:
    if not oferta:
        return "DADOS: nenhuma oferta disponível ainda (diga isso e trabalhe só com o pedido)."
    partes = [f"Oferta: {str(oferta.get('name', '')).replace('[SIMULADO]', '').strip()}"]
    if oferta.get("simulada", True):
        partes.append("ATENÇÃO: oferta SIMULADA (não é dado real de mercado).")
    for chave, rotulo in (("score", "Score"), ("price", "Preço"), ("commission", "Comissão"),
                          ("niche", "Nicho"), ("platform", "Plataforma")):
        if oferta.get(chave) not in (None, ""):
            partes.append(f"{rotulo}: {oferta[chave]}")
    for r in (oferta.get("reasons") or [])[:5]:
        partes.append(f"- {r}")
    return "DADOS REAIS (use só isto):\n" + "\n".join(partes)


class MotorSquads:
    def __init__(self) -> None:
        self.squads: dict[str, Squad] = {}

    # --------------------------------------------------------- ciclo de vida

    def criar(self, pedido: str, presentes: Iterable[str]) -> Squad:
        squad = montar_squad(pedido, presentes)
        self.squads[squad.id] = squad
        self._limitar()
        return squad

    def _limitar(self) -> None:
        if len(self.squads) <= MAX_SQUADS:
            return
        fechados = [s for s in self.squads.values() if s.estado in ("concluido", "parado", "erro")]
        for s in fechados[: len(self.squads) - MAX_SQUADS]:
            self.squads.pop(s.id, None)

    def achar(self, sid: str | None) -> Squad | None:
        """Pelo id; sem id, o que está esperando você (ou o mais recente)."""
        if sid:
            return self.squads.get(sid.strip())
        esperando = [s for s in self.squads.values() if s.estado in ("aguardando_design", "aguardando_aprovacao")]
        if esperando:
            return esperando[-1]
        return list(self.squads.values())[-1] if self.squads else None

    def aprovar(self, squad: Squad, comentario: str = "") -> bool:
        """True se o squad deve voltar a rodar."""
        if comentario:
            squad.comentarios.append(comentario)
        if squad.estado == "aguardando_design":
            squad.estado = "rodando"
            return True
        if squad.estado == "aguardando_aprovacao":
            e = squad.etapa_atual()
            if e:
                e.estado = "feita"
                e.saida = comentario or "Aprovado."
            squad.indice += 1
            squad.estado = "rodando"
            return True
        if squad.estado == "erro":  # tentar de novo a etapa que falhou
            squad.estado = "rodando"
            squad.motivo = ""
            return True
        return False

    def refazer(self, squad: Squad, comentario: str) -> bool:
        """No checkpoint: refaz a etapa de trabalho anterior levando o seu comentário."""
        if squad.estado != "aguardando_aprovacao":
            return False
        squad.comentarios.append(comentario or "Refaça com outra abordagem.")
        cp = squad.etapa_atual()
        if cp:
            cp.estado = "pendente"
        anterior = squad.indice - 1
        while anterior >= 0 and squad.etapas[anterior].tipo != "trabalho":
            anterior -= 1
        if anterior < 0:
            return False
        squad.indice = anterior
        squad.etapas[anterior].estado = "pendente"
        squad.estado = "rodando"
        return True

    def parar(self, squad: Squad) -> None:
        if squad.estado not in ("concluido",):
            squad.estado = "parado"

    # --------------------------------------------------------- execução

    def automatico(self, squad: Squad, etapa: Etapa, oferta: dict[str, Any] | None) -> str:
        """Contas e checagens feitas por REGRA (goose-skills) que a IA recebe prontas."""
        if etapa.manual == "revisao":
            anterior = next((e.saida for e in reversed(squad.etapas[: squad.indice])
                             if e.tipo == "trabalho" and e.saida), "")
            if anterior:
                return ("CHECAGEM AUTOMÁTICA do texto anterior (promessas e política de anúncios). "
                        "Corrija cada alerta:\n" + checar_promessas(anterior).texto())
            return ""
        if etapa.manual != "dados":
            return ""
        margem = margem_da_oferta(oferta)
        if squad.modelo == "campanha":
            vals = _valores(squad.pedido)
            orcamento = vals.get("orcamento") or _orcamento_no_texto(squad.pedido) or 150.0
            conta = conta_campanha(orcamento=orcamento, cpa=vals.get("cpa"), meta_vendas=vals.get("meta"),
                                   lucro_por_venda=margem.lucro_antes_anuncio if margem else None)
            return "CONTA AUTOMÁTICA (use exatamente estes números):\n" + conta.texto()
        if margem is not None:
            return "CONTA AUTOMÁTICA (use exatamente estes números):\n" + margem.texto()
        return "CONTA AUTOMÁTICA: a oferta não tem comissão/preço suficientes; diga o que falta."

    def prompt_etapa(self, squad: Squad, etapa: Etapa, oferta: dict[str, Any] | None) -> tuple[str, str]:
        sistema = f"{REGRAS_GERAIS}\n\nManual desta tarefa: {manual(etapa.manual)}"
        anteriores = [f"[{e.titulo}]\n{e.saida}" for e in squad.etapas[: squad.indice] if e.saida]
        partes = [
            f"Pedido do dono: {squad.pedido or 'trabalhar a melhor oferta do dia'}",
            contexto_texto(oferta),
        ]
        if anteriores:
            partes.append("O QUE O SQUAD JÁ FEZ:\n" + "\n\n".join(anteriores[-3:]))
        if squad.comentarios:
            partes.append("COMENTÁRIOS DO DONO (siga):\n" + "\n".join(f"- {c}" for c in squad.comentarios[-3:]))
        extra = self.automatico(squad, etapa, oferta)
        if extra:
            partes.append(extra)
        partes.append(f"SUA TAREFA AGORA: {etapa.instrucao}")
        return sistema, "\n\n".join(partes)

    async def avancar(self, squad: Squad, executor: Executor, oferta: dict[str, Any] | None,
                      permitidos: set[str], ao_iniciar: Callable[[Etapa], None] | None = None,
                      ao_terminar: Callable[[Etapa], None] | None = None) -> None:
        """Roda etapas de trabalho seguidas até um checkpoint, o fim ou um erro."""
        while squad.estado == "rodando":
            etapa = squad.etapa_atual()
            if etapa is None:
                squad.estado = "concluido"
                return
            if etapa.tipo == "checkpoint":
                etapa.estado = "aguardando"
                squad.estado = "aguardando_aprovacao"
                return
            etapa.estado = "rodando"
            if ao_iniciar:
                ao_iniciar(etapa)
            sistema, prompt = self.prompt_etapa(squad, etapa, oferta)
            extra = self.automatico(squad, etapa, oferta)
            permitidos_aqui = set(permitidos) | set(_NUMERO.findall(squad.pedido + " ".join(squad.comentarios)))
            if etapa.manual == "dados":
                permitidos_aqui |= set(_NUMERO.findall(extra))   # números da conta automática são reais
            try:
                texto = await executor(sistema, prompt)
            finally:
                if ao_terminar:
                    ao_terminar(etapa)
            if squad.estado != "rodando":  # parado enquanto a IA pensava
                etapa.estado = "pendente"
                return
            if not texto or not texto.strip():
                etapa.estado = "erro"
                squad.estado = "erro"
                squad.motivo = "Sem IA disponível agora. Abra o Ollama (ou ligue outra IA) e clique em Tentar de novo."
                return
            etapa.saida, etapa.removidas = filtrar_numeros(texto.strip(), permitidos_aqui)
            if etapa.manual == "revisao" and etapa.saida:
                # Selo final: a versão revisada passa de novo pela checagem por regra.
                etapa.saida += "\n\nChecagem automática da versão final:\n" + checar_promessas(etapa.saida).texto(limite=4)
            etapa.estado = "feita"
            squad.indice += 1

    # --------------------------------------------------------- saída

    def relatorio_md(self, squad: Squad, nome_de: Callable[[str], str]) -> str:
        linhas = [f"# Squad: {squad.nome}", "", f"- Pedido: {squad.pedido or 'melhor oferta do dia'}",
                  f"- Criado em: {squad.criado_em}", f"- Estado: {squad.estado}", ""]
        for e in squad.etapas:
            if e.tipo == "checkpoint":
                linhas += [f"## Checkpoint: {e.titulo}", "", e.saida or "(aguardando)", ""]
            else:
                linhas += [f"## {e.titulo} — {nome_de(e.agente)}", "", e.saida or "(não feito)", ""]
                if e.removidas:
                    linhas += [f"> {e.removidas} linha(s) removida(s): citavam números que não estão nos dados.", ""]
        linhas += ["---", "Squads inspirados no opensquad (github.com/renatoasse/opensquad, MIT)."]
        return "\n".join(linhas)

    def resumo(self, nome_de: Callable[[str], str]) -> dict[str, Any]:
        lista = []
        for s in list(self.squads.values())[::-1]:
            lista.append({
                "id": s.id, "nome": s.nome, "pedido": s.pedido, "estado": s.estado, "pergunta": s.pergunta(),
                "motivo": s.motivo, "criado_em": s.criado_em, "arquivo": s.arquivo,
                "desenho": desenho(s, nome_de) if s.estado == "aguardando_design" else "",
                "etapas": [{"titulo": e.titulo, "tipo": e.tipo, "estado": e.estado, "agente": nome_de(e.agente)
                            if e.agente else "", "saida": e.saida[:1500], "removidas": e.removidas}
                           for e in s.etapas],
            })
        esperando = sum(1 for s in self.squads.values() if s.estado in ("aguardando_design", "aguardando_aprovacao"))
        return {"lista": lista, "esperando": esperando}

    def to_state(self) -> list[dict[str, Any]]:
        return [s.to_dict() for s in self.squads.values()]

    def carregar(self, dados: Any) -> None:
        if not isinstance(dados, list):
            return
        for d in dados:
            try:
                s = Squad.from_dict(d)
            except (TypeError, KeyError):
                continue
            if s.estado == "rodando":  # o app fechou no meio: volta a esperar você
                s.estado = "erro"
                s.motivo = "O app foi fechado no meio desta etapa. Clique em Tentar de novo."
                e = s.etapa_atual()
                if e:
                    e.estado = "erro"
            self.squads[s.id] = s


def _orcamento_no_texto(texto: str) -> float | None:
    m = re.search(r"(?:or[cç]amento|verba)\D{0,15}(\d+(?:[.,]\d+)?)", texto, re.IGNORECASE)
    return float(m.group(1).replace(",", ".")) if m else None


USO_SQUAD = ("Squads: /squad <o que você quer> · /squads · /aprovar [comentário] · "
             "/refazer <o que mudar> · /parar")


def interpretar_comando_squad(texto: str) -> tuple[str, Any] | str | None:
    partes = texto.strip().split(maxsplit=1)
    if not partes:
        return None
    cmd, resto = partes[0].lower(), (partes[1].strip() if len(partes) > 1 else "")
    if cmd == "/squad":
        return ("squad_criar", resto) if resto else "Diga o que o squad deve fazer. " + USO_SQUAD
    if cmd == "/squads":
        return ("squad_listar", None)
    if cmd == "/aprovar":
        return ("squad_aprovar", resto)
    if cmd == "/refazer":
        return ("squad_refazer", resto) if resto else "Diga o que mudar: /refazer <o que mudar>"
    if cmd == "/parar":
        return ("squad_parar", resto)
    return None
