"""Serviço da Análise de Ofertas (NSI) para a interface.

A tela nunca toca no pipeline, na rede ou no LLM: ela chama este serviço,
que roda o ``PipelineNSI`` no ``Executor`` (thread própria), traduz os
eventos de progresso para o stepper e guarda o resultado pronto para os
cartões. Também cuida da lista de ofertas (inbox), da fila "Analisar todas"
e da geração de material original (só depois da confirmação do dono).
"""

from __future__ import annotations

import asyncio
import logging
import queue
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from ..ia.nsi_comando import ComandoNSI, parametros_das_observacoes
from ..ia.nsi_fetcher import UrlInvalida, checar_forma_url, extrair_urls
from ..ia.nsi_schema import (
    ORIGEM_ESTIMADO,
    ORIGEM_INDISPONIVEL,
    ORIGEM_INFORMADO,
    ORIGEM_MEDIDO,
    Metrica,
    TextoOrigem,
)
from ..orquestrador.nsi_entradas import CAMINHO_INBOX_PADRAO
from ..orquestrador.nsi_pipeline import (
    AGENTE_POR_ETAPA,
    ETAPA_COLETOR,
    ETAPA_ESTIMADOR,
    ETAPA_ESTRATEGA,
    ETAPA_ORCAMENTO,
    ETAPA_RED_TEAM,
    ETAPA_RISCO,
    ETAPA_TRAFEGO,
    ETAPA_VEREDITO,
    ETAPAS_NIVEL_1,
    ETAPAS_NIVEL_2,
    ETAPAS_NIVEL_3,
    STATUS_CANCELADO,
    STATUS_ERRO,
    STATUS_OK,
    STATUS_PENDENTE,
    STATUS_RODANDO,
    FONTE_DONO,
    EventoProgresso,
    ResultadoPipeline,
)
from ..orquestrador.nsi_relatorio import GeradorRelatorioNSI, RelatorioNSI
from ..ui.trabalhos import CANCELADO, CONCLUIDO, ERRO, PROGRESSO, ControleTrabalho, EventoTrabalho, Executor

logger = logging.getLogger(__name__)

TRABALHO_ANALISE = "nsi_analise"
TRABALHO_MATERIAL = "nsi_material"
NIVEIS = (1, 2, 3)
NIVEL_PADRAO = 3

# Etapas do stepper (rótulo da tela → etapas do pipeline que alimentam aquela linha).
ETAPAS_STEPPER: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Coletor", (ETAPA_COLETOR,)),
    ("Tráfego e escala", (ETAPA_TRAFEGO,)),
    ("Estimador", (ETAPA_ESTIMADOR,)),
    ("Revisor de Risco", (ETAPA_RISCO, ETAPA_RED_TEAM)),
    ("Estrategista", (ETAPA_ESTRATEGA,)),
    ("Orçamento", (ETAPA_ORCAMENTO,)),
    ("Veredito", (ETAPA_VEREDITO,)),
)
ETAPAS_POR_NIVEL = {1: ETAPAS_NIVEL_1, 2: ETAPAS_NIVEL_2, 3: ETAPAS_NIVEL_3}

ETIQUETA = {
    ORIGEM_MEDIDO: "medido",
    ORIGEM_ESTIMADO: "estimado",
    ORIGEM_INFORMADO: "informado",
    ORIGEM_INDISPONIVEL: "indisponível",
}
TOM_ETIQUETA = {"medido": "sucesso", "estimado": "alerta", "informado": "info", "indisponível": "neutro"}
TOM_VEREDITO = {
    "VALE TESTAR": "sucesso",
    "TESTAR COM CAUTELA": "alerta",
    "NÃO VALE": "perigo",
    "DADOS INSUFICIENTES": "neutro",
}
INDISPONIVEL = "indisponível"
MAX_LIMITACOES = 6
FONTES_MEDIDAS = frozenset({"html", "url", "utm"})
MARCA_LLM_INDISPONIVEL = "LLM indisponível"


@dataclass(slots=True, frozen=True)
class Notificacao:
    """O que a tela deve avisar. ``registrar`` = falha inesperada: vai para o app.log com os detalhes."""

    texto: str
    tom: str = "info"
    detalhes: str = ""
    registrar: bool = False


# ===================================================================== estado

@dataclass(slots=True)
class EtapaTela:
    nome: str
    status: str = STATUS_PENDENTE
    mensagem: str = ""


@dataclass(slots=True)
class LinhaCartao:
    rotulo: str
    valor: str
    etiqueta: str | None = None  # medido | estimado | informado | indisponível (None = texto)


@dataclass(slots=True)
class CartaoResultado:
    titulo: str
    linhas: list[LinhaCartao] = field(default_factory=list)


@dataclass(slots=True)
class ItemInbox:
    url: str
    status: str = "na lista"
    tom: str = "neutro"
    produto: str = ""   # sugestão do Radar: nome do produto (o link é a busca na Biblioteca de Anúncios)
    origem: str = ""    # "" = link colado pelo dono | ORIGEM_RADAR


ORIGEM_RADAR = "radar"
MARCA_RADAR = "  # radar: "  # no arquivo da lista: "<link>  # radar: <produto>"


FASE_VAZIO, FASE_CARREGANDO, FASE_SUCESSO, FASE_ERRO, FASE_CANCELADO = (
    "vazio", "carregando", "sucesso", "erro", "cancelado",
)


@dataclass(slots=True)
class EstadoAnalise:
    fase: str = FASE_VAZIO
    url: str = ""
    nivel: int = NIVEL_PADRAO
    etapas: list[EtapaTela] = field(default_factory=list)
    etapa_atual: str | None = None
    resultado: ResultadoPipeline | None = None
    relatorio: RelatorioNSI | None = None
    erro: str = ""
    cancelando: bool = False
    material_status: str = ""


class PipelineLike(Protocol):
    cancelamento: Any

    def executar(self, comando: ComandoNSI) -> ResultadoPipeline: ...


FabricaPipeline = Callable[["queue.Queue[EventoProgresso]"], PipelineLike]


class _FilaPonte(queue.Queue):  # type: ignore[type-arg]
    """Fila do pipeline que repassa cada evento ao executor da interface."""

    def __init__(self, controle: ControleTrabalho) -> None:
        super().__init__()
        self._controle = controle

    def put(self, item: Any, block: bool = True, timeout: float | None = None) -> None:
        self._controle.emitir(item)


# ===================================================================== validação

def extrair_link(texto: str) -> str:
    """O primeiro link http/https do texto (o dono pode colar uma frase inteira)."""
    achados = extrair_urls(texto)
    return achados[0] if achados else texto.strip()


def validar_url(texto: str) -> str | None:
    """Mensagem de erro inline, ou ``None`` se o link é aceitável (sem rede)."""
    limpo = texto.strip()
    if not limpo:
        return "Cole o link da oferta."
    if not extrair_urls(limpo):
        if " " in limpo or "." not in limpo:
            return "Isso não parece um link. Cole o endereço completo, começando com https://"
        if "://" not in limpo:
            return "O link precisa começar com http:// ou https://"
    try:
        checar_forma_url(extrair_link(limpo))
    except UrlInvalida as exc:
        return str(exc)
    return None


def observacoes_do_campo(texto: str, observacoes: str) -> str:
    """O que veio junto do link no campo (fora o link) soma às observações do dono."""
    link = extrair_link(texto)
    resto = " ".join(texto.replace(link, " ").split())
    return " ".join(p for p in (resto, observacoes.strip()) if p)


# ===================================================================== cartões

def _indisponivel(nota: str = "") -> str:
    return f"{INDISPONIVEL} — {nota}" if nota else INDISPONIVEL


def _metrica(rotulo: str, m: Metrica | None, casas: int = 2, prefixo: str = "") -> LinhaCartao:
    if m is None or not m.disponivel:
        return LinhaCartao(rotulo, _indisponivel(m.nota if m else ""), ETIQUETA[ORIGEM_INDISPONIVEL])
    texto = m.formatado(casas, prefixo).rsplit(" [", 1)[0]
    return LinhaCartao(rotulo, texto, ETIQUETA.get(m.origem, m.origem))


def _texto_origem(rotulo: str, t: TextoOrigem) -> LinhaCartao:
    if not t.disponivel:
        return LinhaCartao(rotulo, _indisponivel(t.nota), ETIQUETA[ORIGEM_INDISPONIVEL])
    return LinhaCartao(rotulo, t.valor, ETIQUETA.get(t.origem, t.origem))


def _lista(rotulo: str, valores: list[str], etiqueta: str | None = None) -> LinhaCartao:
    if not valores:
        return LinhaCartao(rotulo, INDISPONIVEL, ETIQUETA[ORIGEM_INDISPONIVEL] if etiqueta else None)
    return LinhaCartao(rotulo, " · ".join(valores), etiqueta)


def _etiqueta_fonte(fonte: str) -> str:
    """Etiqueta de um sinal/origem pela fonte: HTML/URL = medido, dono = informado, LLM = estimado."""
    if fonte in FONTES_MEDIDAS:
        return ETIQUETA[ORIGEM_MEDIDO]
    if fonte in (FONTE_DONO, "observações"):
        return ETIQUETA[ORIGEM_INFORMADO]
    return ETIQUETA[ORIGEM_ESTIMADO]


def _limitacoes(r: ResultadoPipeline) -> list[LinhaCartao]:
    """O que ficou de fora e por quê (campos indisponíveis, LLM desligado, falhas)."""
    textos: list[str] = list(r.erros)
    blocos = [r.trafego.linhas if r.trafego else [], r.risco.linhas if r.risco else [],
              r.estrategia.linhas if r.estrategia else []]
    if any(MARCA_LLM_INDISPONIVEL in linha for bloco in blocos for linha in bloco):
        textos.append("LLM local (Ollama) indisponível: as etapas seguiram só com a camada determinística.")
    if r.ficha is not None:
        textos += r.ficha.limitacoes
    if r.trafego is not None:
        textos += r.trafego.lacunas
    vistos: list[str] = []
    for texto in textos:
        if texto and texto not in vistos:
            vistos.append(texto)
    return [LinhaCartao("", t) for t in vistos[:MAX_LIMITACOES]]


def _moeda(valor: float) -> str:
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def cartoes_do_resultado(r: ResultadoPipeline) -> list[CartaoResultado]:
    """Os cartões da tela, na ordem da especificação. Todo número leva etiqueta."""
    cartoes: list[CartaoResultado] = []
    ficha = r.ficha
    if r.veredito is not None:
        v = r.veredito
        linhas = [LinhaCartao("Nota", f"{v.nota}/100", ETIQUETA[ORIGEM_ESTIMADO]), LinhaCartao("Classe", v.classe)]
        linhas += [LinhaCartao("", j) for j in v.justificativa[:5]]
        cartoes.append(CartaoResultado("Veredito", linhas))
    if r.trafego is not None or ficha is not None:
        origens = r.trafego.origens if r.trafego else (ficha.origem_trafego if ficha else [])
        linhas = [LinhaCartao(str(o.get("canal", o.get("origem", "origem"))), str(o.get("evidencia", o.get("motivo", ""))),
                              _etiqueta_fonte(str(o.get("fonte", ""))))
                  for o in origens[:4]]
        if r.trafego and r.trafego.lacunas:
            linhas.append(LinhaCartao("Lacunas", r.trafego.lacunas[0]))
        cartoes.append(CartaoResultado("Tráfego", linhas or [LinhaCartao("Origem", INDISPONIVEL)]))
    if ficha is not None:
        cartoes.append(CartaoResultado("Funil", [
            _texto_origem("Oferta", ficha.nome),
            _metrica("Preço", ficha.preco, prefixo="R$ "),
            _metrica("Preço original", ficha.preco_original, prefixo="R$ "),
            _metrica("Comissão", ficha.comissao, prefixo="R$ "),
            _texto_origem("Garantia", ficha.garantia),
            _lista("Etapas visíveis", [str(link.get("tipo", link.get("rotulo", ""))) for link in ficha.links_funil][:5],
                   ETIQUETA[ORIGEM_MEDIDO]),
        ]))
    if r.estimativa is not None:
        e = r.estimativa
        linhas = [
            _metrica("Ticket", e.ticket, prefixo="R$ "),
            _metrica("Margem por venda", e.margem_por_venda, prefixo="R$ "),
            _metrica("CPA de equilíbrio", e.cpa_equilibrio, prefixo="R$ "),
            _metrica("ROAS de equilíbrio", e.roas_equilibrio),
            _metrica("CPA alvo", e.cpa_alvo, prefixo="R$ "),
        ]
        for c in e.cenarios:
            linhas.append(LinhaCartao(f"Cenário {c.nome}", f"lucro {_moeda(c.lucro)} · ROAS {c.roas:.2f}".replace(".", ","),
                                      ETIQUETA[ORIGEM_ESTIMADO]))
        cartoes.append(CartaoResultado("Estimativas", linhas))
    if ficha is not None:
        cartoes.append(CartaoResultado("Stack e rastreamento", [
            _lista("Plataforma", [ficha.plataforma] if ficha.plataforma else [], ETIQUETA[ORIGEM_MEDIDO]),
            _lista("Checkout", [ficha.checkout] if ficha.checkout else [], ETIQUETA[ORIGEM_MEDIDO]),
            _lista("Stack", ficha.stack, ETIQUETA[ORIGEM_MEDIDO]),
            _lista("Pixels", ficha.pixels, ETIQUETA[ORIGEM_MEDIDO]),
            _lista("UTMs", ficha.utms, ETIQUETA[ORIGEM_MEDIDO]),
        ]))
        sinais = r.trafego.sinais if r.trafego else ficha.sinais_escala
        cartoes.append(CartaoResultado("Sinais de escala", [
            LinhaCartao(str(s.get("sinal", s.get("nome", "sinal"))), str(s.get("indica", s.get("evidencia", ""))),
                        _etiqueta_fonte(str(s.get("fonte", ""))))
            for s in sorted(sinais, key=lambda s: s.get("fonte") != FONTE_DONO)[:6]
        ] or [LinhaCartao("Sinais", "nenhum sinal encontrado no HTML")]))
    if r.risco is not None:
        cartoes.append(CartaoResultado("Riscos", [
            LinhaCartao(f"{risco.tipo} ({risco.nivel})", risco.descricao) for risco in r.risco.riscos[:5]
        ] or [LinhaCartao("Riscos", "nenhum risco apontado")]))
    if r.estrategia is not None:
        s = r.estrategia
        cartoes.append(CartaoResultado("Como replicar", [
            LinhaCartao("Ângulo", s.angulo or INDISPONIVEL),
            LinhaCartao("Promessa", s.promessa or INDISPONIVEL),
            _lista("Funil", s.funil[:4]),
            LinhaCartao("Táticas", f"{len(s.taticas)} ({sum(t.e_hipotese for t in s.taticas)} hipóteses)",
                        ETIQUETA[ORIGEM_MEDIDO]),
        ]))
    if r.orcamento is not None:
        o = r.orcamento
        cartoes.append(CartaoResultado("Orçamento de teste", [
            _metrica("CPA alvo", o.cpa_alvo, prefixo="R$ "),
            LinhaCartao("Criativos × k", f"{o.n_criativos} × {o.k_cpa:g}".replace(".", ","), "informado"),
            _metrica("Gasto por criativo", o.gasto_por_criativo, prefixo="R$ "),
            _metrica("Mínimo", o.orcamento_minimo, prefixo="R$ "),
            _metrica("Recomendado", o.orcamento_recomendado, prefixo="R$ "),
            _metrica("Teto do bolso", o.teto, prefixo="R$ "),
        ]))
    limitacoes = _limitacoes(r)
    if limitacoes:
        cartoes.append(CartaoResultado("Fontes e limitações", limitacoes))
    return cartoes


def resumo_texto(estado: EstadoAnalise) -> str:
    """Resumo curto para copiar (sem dado de terceiro além da URL analisada)."""
    r = estado.resultado
    if r is None:
        return ""
    partes = [f"Análise de oferta: {estado.url} (nível {estado.nivel})"]
    if r.veredito is not None:
        partes.append(f"Veredito: {r.veredito.classe} — nota {r.veredito.nota}/100 [estimado]")
    if r.ficha is not None:
        partes.append(f"Preço: {_metrica('', r.ficha.preco, prefixo='R$ ').valor} [{_metrica('', r.ficha.preco).etiqueta}]")
    if r.orcamento is not None:
        rec = _metrica("", r.orcamento.orcamento_recomendado, prefixo="R$ ")
        partes.append(f"Orçamento de teste recomendado: {rec.valor} [{rec.etiqueta}]")
    if estado.relatorio is not None:
        partes.append(f"Relatório: {estado.relatorio.caminho_md}")
    return "\n".join(partes)


# ===================================================================== serviço

class ServicoNSI:
    def __init__(
        self,
        executor: Executor,
        reports_dir: Path,
        fabrica_pipeline: FabricaPipeline,
        *,
        caminho_inbox: Path = CAMINHO_INBOX_PADRAO,
    ) -> None:
        self.executor = executor
        self.reports_dir = Path(reports_dir)
        self.fabrica_pipeline = fabrica_pipeline
        self.caminho_inbox = Path(caminho_inbox)
        self.estado = EstadoAnalise()
        self.inbox: list[ItemInbox] = self._ler_inbox()
        self.abrir_link: Callable[[str], Any] = webbrowser.open
        self.fila: list[str] = []
        self._nivel_fila = NIVEL_PADRAO

    # ------------------------------------------------------------ consultas

    @property
    def rodando(self) -> bool:
        return self.executor.rodando(TRABALHO_ANALISE)

    @property
    def gerando_material(self) -> bool:
        return self.executor.rodando(TRABALHO_MATERIAL)

    def agente_ativo(self) -> str | None:
        if not self.rodando or self.estado.etapa_atual is None:
            return None
        return AGENTE_POR_ETAPA.get(self.estado.etapa_atual)

    def rotulo_etapa_atual(self) -> str:
        """Nome da etapa atual como o stepper mostra (ex.: "Revisor de Risco")."""
        atual = self.estado.etapa_atual
        return next((rotulo for rotulo, internas in ETAPAS_STEPPER if atual in internas), atual or "")

    def pode_gerar_material(self) -> bool:
        r = self.estado.resultado
        return (self.estado.fase == FASE_SUCESSO and r is not None and r.veredito is not None
                and r.veredito.vale_testar and r.material is None and not self.gerando_material)

    def cartoes(self) -> list[CartaoResultado]:
        return cartoes_do_resultado(self.estado.resultado) if self.estado.resultado else []

    # ------------------------------------------------------------ análise

    def iniciar(self, texto: str, nivel: int = NIVEL_PADRAO, observacoes: str = "") -> str | None:
        """Começa a análise. Devolve a mensagem de erro (inline) ou ``None``.

        ``texto`` pode ser o link sozinho ou uma frase com o link no meio; o
        resto da frase soma às observações (dado informado pelo dono).
        """
        erro = validar_url(texto)
        if erro:
            return erro
        normalizada = checar_forma_url(extrair_link(texto))
        if self.rodando:
            if normalizada == self.estado.url:
                return "Essa oferta já está sendo analisada."
            return "Já existe uma análise rodando. Cancele ou espere ela terminar."
        nivel = nivel if nivel in NIVEIS else NIVEL_PADRAO
        observacoes = observacoes_do_campo(texto, observacoes)
        etapas_nivel = ETAPAS_POR_NIVEL[nivel]
        self.estado = EstadoAnalise(
            fase=FASE_CARREGANDO,
            url=normalizada,
            nivel=nivel,
            etapas=[EtapaTela(rotulo) for rotulo, internas in ETAPAS_STEPPER
                    if any(etapa in etapas_nivel for etapa in internas)],
        )
        self._marcar_inbox(normalizada, "analisando", "info")
        comando = ComandoNSI(url=normalizada, nivel=nivel, observacoes=observacoes,
                             texto_original=texto.strip(), parametros=parametros_das_observacoes(observacoes))

        def tarefa(controle: ControleTrabalho) -> tuple[ResultadoPipeline, RelatorioNSI]:
            pipeline = self.fabrica_pipeline(_FilaPonte(controle))
            pipeline.cancelamento = controle.evento_cancelar
            resultado = pipeline.executar(comando)
            relatorio = GeradorRelatorioNSI(self.reports_dir).gerar(resultado)
            return resultado, relatorio

        self.executor.submeter(TRABALHO_ANALISE, tarefa)
        return None

    def cancelar(self) -> None:
        if self.rodando:
            self.estado.cancelando = True
            self.executor.cancelar(TRABALHO_ANALISE)
        self.fila.clear()

    def nova_analise(self) -> None:
        if not self.rodando:
            self.estado = EstadoAnalise()

    def ao_evento(self, evento: EventoTrabalho) -> Notificacao | None:
        """Atualiza o estado. Devolve o aviso para a tela (ou None)."""
        if evento.trabalho == TRABALHO_MATERIAL:
            return self._evento_material(evento)
        if evento.trabalho != TRABALHO_ANALISE:
            return None
        if evento.tipo == PROGRESSO and isinstance(evento.dados, EventoProgresso):
            self._progresso(evento.dados)
            return None
        aviso = self._final(evento)
        self._proximo_da_fila()
        return aviso

    def _progresso(self, ev: EventoProgresso) -> None:
        if ev.status == STATUS_RODANDO:
            self.estado.etapa_atual = ev.etapa
        for rotulo, internas in ETAPAS_STEPPER:
            if ev.etapa not in internas:
                continue
            linha = next((e for e in self.estado.etapas if e.nome == rotulo), None)
            if linha is None:
                return
            if ev.status == STATUS_PENDENTE and linha.status != STATUS_PENDENTE:
                return
            if linha.status == STATUS_ERRO and ev.status == STATUS_OK:
                return
            linha.status = ev.status if ev.status in (STATUS_PENDENTE, STATUS_RODANDO, STATUS_OK, STATUS_ERRO,
                                                      STATUS_CANCELADO) else linha.status
            linha.mensagem = ev.mensagem if ev.status != STATUS_PENDENTE else ""
            return

    def _final(self, evento: EventoTrabalho) -> Notificacao | None:
        self.estado.etapa_atual = None
        self.estado.cancelando = False
        if evento.tipo == CANCELADO:
            return self._cancelada()
        if evento.tipo == ERRO:
            self._encerrar_etapas(STATUS_ERRO)
            self.estado.fase, self.estado.erro = FASE_ERRO, evento.mensagem
            self._marcar_inbox(self.estado.url, "erro", "perigo")
            return Notificacao(evento.mensagem, "perigo", evento.detalhe, registrar=True)
        if evento.tipo != CONCLUIDO:
            return None
        resultado, relatorio = evento.dados
        self.estado.resultado, self.estado.relatorio = resultado, relatorio
        if resultado.cancelado:
            return self._cancelada()
        falha = (Notificacao(resultado.erros[-1] if resultado.erros else "Falha inesperada.", "perigo",
                             resultado.detalhe_erro, registrar=True) if resultado.detalhe_erro else None)
        sem_dados = resultado.ficha is None or (resultado.erros and resultado.veredito is None
                                                and resultado.estimativa is None)
        if sem_dados:
            self._encerrar_etapas(STATUS_ERRO)
            self.estado.fase = FASE_ERRO
            self.estado.erro = "; ".join(resultado.erros[:2]) or "A coleta não trouxe dados."
            self._marcar_inbox(self.estado.url, "erro", "perigo")
            return falha
        self._encerrar_etapas(STATUS_ERRO)
        self.estado.fase = FASE_SUCESSO
        classe = resultado.veredito.classe if resultado.veredito else "concluída"
        self._marcar_inbox(self.estado.url, classe, TOM_VEREDITO.get(classe, "sucesso"))
        return falha or Notificacao(f"Análise concluída: {classe}.", "sucesso")

    def _cancelada(self) -> Notificacao:
        self._encerrar_etapas(STATUS_CANCELADO)
        self.estado.fase = FASE_CANCELADO
        self._marcar_inbox(self.estado.url, "cancelada", "alerta")
        return Notificacao("Análise cancelada.", "alerta")

    def _encerrar_etapas(self, status_rodando: str) -> None:
        """Fecha o stepper: a etapa que rodava recebe ``status_rodando``; as que nem começaram, "cancelado"."""
        for etapa in self.estado.etapas:
            if etapa.status == STATUS_RODANDO:
                etapa.status = status_rodando
            elif etapa.status == STATUS_PENDENTE:
                etapa.status = STATUS_CANCELADO

    # ------------------------------------------------------------ material

    def gerar_material(self, gerador: Any) -> bool:
        """Gera o material original (chamar só depois do diálogo de confirmação)."""
        if not self.pode_gerar_material():
            return False
        resultado = self.estado.resultado
        assert resultado is not None and resultado.ficha is not None
        estrategia = resultado.estrategia
        reports_dir = self.reports_dir

        def tarefa(controle: ControleTrabalho) -> tuple[Any, RelatorioNSI]:
            material = asyncio.run(gerador.gerar(
                resultado.ficha,
                angulo=estrategia.angulo if estrategia else "",
                estrutura=estrategia.estrutura_oferta if estrategia else [],
            ))
            resultado.material = material
            resultado.material_decisao = {"gerar": True, "motivo": "botão de gerar confirmado pelo dono",
                                          "perguntou": True}
            return material, GeradorRelatorioNSI(reports_dir).gerar(resultado)

        self.estado.material_status = "gerando"
        return self.executor.submeter(TRABALHO_MATERIAL, tarefa)

    def _evento_material(self, evento: EventoTrabalho) -> Notificacao | None:
        if evento.tipo == CONCLUIDO:
            material, relatorio = evento.dados
            self.estado.relatorio = relatorio
            self.estado.material_status = "gerado" if getattr(material, "ok", False) else "com avisos"
            avisos = getattr(material, "avisos", [])
            if avisos:
                return Notificacao(f"Material com avisos: {avisos[0]}", "alerta")
            return Notificacao("Material original gerado.", "sucesso")
        if evento.tipo == ERRO:
            self.estado.material_status = ""
            return Notificacao(evento.mensagem, "perigo", evento.detalhe, registrar=True)
        if evento.tipo == CANCELADO:
            self.estado.material_status = ""
        return None

    # ------------------------------------------------------------ inbox e fila

    def _ler_inbox(self) -> list[ItemInbox]:
        try:
            linhas = self.caminho_inbox.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return []
        except OSError as exc:
            logger.warning("Inbox de ofertas ilegível: %s", exc)
            return []
        itens: list[ItemInbox] = []
        for linha in linhas:
            if not linha.strip() or linha.lstrip().startswith("#"):
                continue
            if MARCA_RADAR in linha:
                url, produto = linha.split(MARCA_RADAR, 1)
                itens.append(ItemInbox(url.strip(), "do Radar", "info", produto.strip(), ORIGEM_RADAR))
            else:
                itens.append(ItemInbox(linha.strip()))
        return itens

    def _salvar_inbox(self) -> None:
        cabecalho: list[str] = []
        if self.caminho_inbox.exists():
            cabecalho = [linha for linha in self.caminho_inbox.read_text(encoding="utf-8").splitlines()
                         if linha.lstrip().startswith("#")]
        self.caminho_inbox.parent.mkdir(parents=True, exist_ok=True)
        linhas = [f"{i.url}{MARCA_RADAR}{i.produto}" if i.origem == ORIGEM_RADAR else i.url for i in self.inbox]
        conteudo = "\n".join([*cabecalho, *linhas]) + "\n"
        self.caminho_inbox.write_text(conteudo, encoding="utf-8")

    def adicionar_inbox(self, url: str) -> str | None:
        erro = validar_url(url)
        if erro:
            return erro
        normalizada = checar_forma_url(url)
        if any(item.url == normalizada for item in self.inbox):
            return "Essa URL já está na lista."
        self.inbox.append(ItemInbox(normalizada))
        self._salvar_inbox()
        return None

    def adicionar_radar(self, payload: dict[str, Any]) -> str | None:
        """OPORTUNIDADE do Radar: entra na lista com o link de busca na Biblioteca de Anúncios."""
        produto = str(payload.get("produto", "")).strip()
        link = str(payload.get("link_anuncios", "")).strip()
        if not produto or not link.startswith("https://"):
            return "Sugestão do Radar sem produto ou sem link."
        if any(i.origem == ORIGEM_RADAR and i.produto.lower() == produto.lower() for i in self.inbox):
            return "Esse produto do Radar já está na lista."
        self.inbox.append(ItemInbox(link, "do Radar", "info", produto, ORIGEM_RADAR))
        self._salvar_inbox()
        return None

    def item_radar(self, url: str) -> ItemInbox | None:
        return next((i for i in self.inbox if i.url == url and i.origem == ORIGEM_RADAR), None)

    def abrir_sugestao(self, url: str) -> bool:
        """Sugestão do Radar não é página de oferta: abre os anúncios no navegador para o dono escolher."""
        item = self.item_radar(url)
        if item is None:
            return False
        self.abrir_link(item.url)
        return True

    def remover_inbox(self, url: str) -> None:
        self.inbox = [item for item in self.inbox if item.url != url]
        self.fila = [u for u in self.fila if u != url]
        self._salvar_inbox()

    def analisar_todas(self, nivel: int = NIVEL_PADRAO) -> int:
        """Põe toda a lista na fila; roda uma de cada vez. Devolve quantas entraram."""
        self.fila = list(dict.fromkeys(item.url for item in self.inbox if item.origem != ORIGEM_RADAR
                                       and (item.url != self.estado.url or not self.rodando)))
        self._nivel_fila = nivel
        for url in self.fila:
            self._marcar_inbox(url, "na fila", "neutro")
        quantidade = len(self.fila)
        if not self.rodando:
            self._proximo_da_fila()
        return quantidade

    def _proximo_da_fila(self) -> None:
        while self.fila and not self.rodando:
            url = self.fila.pop(0)
            if self.iniciar(url, self._nivel_fila) is None:
                return

    def _marcar_inbox(self, url: str, status: str, tom: str) -> None:
        for item in self.inbox:
            if item.url == url:
                item.status, item.tom = status, tom
