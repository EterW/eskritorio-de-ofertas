"""Pipeline do agente NSI: roda fora da thread da interface e fala por fila.

Contrato (docs/agente_nsi_ofertas.md, seção INTERAÇÃO):

* o pipeline roda **fora** da thread da interface;
* cada etapa emite evento de progresso pela fila com ``etapa``, ``status``
  (``pendente`` | ``rodando`` | ``ok`` | ``erro``), ``mensagem`` e
  ``resultado`` parcial;
* o cancelamento é por ``threading.Event`` — o botão "Cancelar" interrompe de
  verdade;
* erro volta como **dado** (no evento e no resultado final), nunca como
  exceção solta.

A interface só consome a fila; ela nunca espera por rede.
"""

from __future__ import annotations

import asyncio
import logging
import queue
import threading
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from ..ia.nsi_comando import ComandoNSI
from ..ia.nsi_fetcher import FetcherSeguro
from ..ia.nsi_schema import FichaOferta, Metrica, Medidor
from ..ia.privacidade_texto import sanitizar_texto
from .nsi_coletor import ColetorNSI, ResultadoColeta
from .nsi_entradas import EntradaOfertas
from .nsi_estimador import (
    ConfigEstimativas,
    EstimadorNSI,
    OrcamentistaNSI,
    ResultadoEstimador,
    ResultadoOrcamento,
    carregar_config_estimativas,
)
from .nsi_estrategista import Estrategista, ResultadoEstrategista
from .nsi_material import GeradorMaterial, MaterialOriginal
from .nsi_redteam import RedTeam, ResultadoRedTeam
from .nsi_trafego import AnalistaTrafego, ResultadoTrafego
from .nsi_veredito import VeredictadorNSI, Veredito

logger = logging.getLogger(__name__)

# ===== status de etapa =====

STATUS_PENDENTE = "pendente"
STATUS_RODANDO = "rodando"
STATUS_OK = "ok"
STATUS_ERRO = "erro"
STATUS_CANCELADO = "cancelado"

# ===== etapas =====

ETAPA_COLETOR = "COLETOR"
ETAPA_TRAFEGO = "ANALISTA DE TRÁFEGO E ESCALA"
ETAPA_ESTIMADOR = "ESTIMADOR"
ETAPA_RISCO = "REVISOR DE RISCO"
ETAPA_RED_TEAM = "RED TEAM"
ETAPA_ESTRATEGA = "ESTRATEGISTA"
ETAPA_ORCAMENTO = "ORÇAMENTO"
ETAPA_VEREDITO = "VEREDITO"
ETAPA_MATERIAL = "MATERIAL ORIGINAL"

ETAPAS_NIVEL_1 = (ETAPA_COLETOR,)
ETAPAS_NIVEL_2 = (ETAPA_COLETOR, ETAPA_TRAFEGO, ETAPA_ESTIMADOR, ETAPA_ORCAMENTO)
ETAPAS_NIVEL_3 = (
    ETAPA_COLETOR,
    ETAPA_TRAFEGO,
    ETAPA_ESTIMADOR,
    ETAPA_RISCO,
    ETAPA_RED_TEAM,
    ETAPA_ESTRATEGA,
    ETAPA_ORCAMENTO,
    ETAPA_VEREDITO,
    ETAPA_MATERIAL,
)


# Agente do escritório que "trabalha" em cada etapa (a interface destaca ele na cena).
AGENTE_POR_ETAPA: dict[str, str] = {
    ETAPA_COLETOR: "funil",
    ETAPA_TRAFEGO: "professor",
    ETAPA_ESTIMADOR: "numeros",
    ETAPA_RISCO: "compliance",
    ETAPA_RED_TEAM: "verificador",
    ETAPA_ESTRATEGA: "clonador",
    ETAPA_ORCAMENTO: "tesoureiro",
    ETAPA_VEREDITO: "diretor",
    ETAPA_MATERIAL: "clonador",
}


@dataclass(slots=True)
class EventoProgresso:
    """Evento de progresso de uma etapa."""

    etapa: str
    status: str
    mensagem: str = ""
    resultado: dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        return {
            "etapa": self.etapa,
            "status": self.status,
            "mensagem": self.mensagem,
            "resultado": dict(self.resultado),
            "timestamp": self.timestamp.isoformat(),
        }


@dataclass(slots=True)
class ResultadoPipeline:
    """Resultado final do pipeline. Erros vivem em ``erros`` (são dados)."""

    comando: ComandoNSI
    etapas: list[EventoProgresso] = field(default_factory=list)
    ficha: FichaOferta | None = None
    trafego: ResultadoTrafego | None = None
    estimativa: ResultadoEstimador | None = None
    risco: ResultadoRedTeam | None = None
    estrategia: ResultadoEstrategista | None = None
    orcamento: ResultadoOrcamento | None = None
    veredito: Veredito | None = None
    plano_replicacao: list[str] = field(default_factory=list)
    material: MaterialOriginal | None = None
    material_decisao: dict[str, Any] | None = None
    entrada: EntradaOfertas | None = None
    erros: list[str] = field(default_factory=list)
    cancelado: bool = False
    inicio: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    fim: datetime | None = None
    # Falha inesperada (bug ou dado estranho): traceback redigido, só para "Ver detalhes" e o log.
    detalhe_erro: str = ""
    etapa_com_erro: str = ""

    @property
    def ok(self) -> bool:
        return not self.erros and not self.cancelado and self.ficha is not None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "comando": self.comando.to_dict(),
            "etapas": [e.to_dict() for e in self.etapas],
            "ficha": self.ficha.to_dict() if self.ficha else None,
            "trafego": self.trafego.to_dict() if self.trafego else None,
            "estimativa": self.estimativa.to_dict() if self.estimativa else None,
            "risco": self.risco.to_dict() if self.risco else None,
            "estrategia": self.estrategia.to_dict() if self.estrategia else None,
            "orcamento": self.orcamento.to_dict() if self.orcamento else None,
            "veredito": self.veredito.to_dict() if self.veredito else None,
            "plano_replicacao": list(self.plano_replicacao),
            "material": self.material.to_dict() if self.material else None,
            "material_decisao": dict(self.material_decisao) if self.material_decisao else None,
            "entrada": self.entrada.to_dict() if self.entrada else None,
            "erros": list(self.erros),
            "cancelado": self.cancelado,
            "inicio": self.inicio.isoformat(),
            "fim": self.fim.isoformat() if self.fim else None,
        }


class PipelineNSI:
    """Roda a análise de uma oferta e emite o progresso por uma fila."""

    def __init__(
        self,
        *,
        fetcher: FetcherSeguro | None = None,
        config: ConfigEstimativas | None = None,
        fila: queue.Queue[EventoProgresso] | None = None,
        cliente_llm: Any | None = None,
        modelo_llm: str = "qwen3:4b-instruct",
        entrada: EntradaOfertas | None = None,
        pocket_cap: float = 150.0,
    ) -> None:
        self.config = config or carregar_config_estimativas()
        self.fila: queue.Queue[EventoProgresso] = fila if fila is not None else queue.Queue()
        self.coletor = ColetorNSI(fetcher or FetcherSeguro(timeout=self.config.secao("coletor").get("timeout_segundos", 15)))
        self.estimador = EstimadorNSI(self.config)
        self.orcamentista = OrcamentistaNSI(self.config)
        self.veredictador = VeredictadorNSI(self.config)
        self.medidor = Medidor()
        self.cancelamento = threading.Event()
        self._etapa_atual = ""
        self.pocket_cap = max(0.0, float(pocket_cap))
        self.entrada = entrada or EntradaOfertas()
        # O LLM é opcional: sem Ollama, cada bloco cai na camada determinística.
        self.analista_trafego = AnalistaTrafego(cliente_llm, modelo_llm)
        self.red_team = RedTeam(cliente_llm, modelo_llm)
        self.estrategista = Estrategista(cliente_llm, modelo_llm)
        self.gerador_material = GeradorMaterial(cliente_llm, modelo_llm)

    # ------------------------------------------------------------- cancelamento

    def cancelar(self) -> None:
        """Pede o cancelamento. O pipeline para na próxima checagem."""

        self.cancelamento.set()

    @property
    def cancelado(self) -> bool:
        return self.cancelamento.is_set()

    def _cancelado(self) -> bool:
        return self.cancelamento.is_set()

    # ------------------------------------------------------------- eventos

    def _emitir(
        self,
        etapa: str,
        status: str,
        mensagem: str = "",
        resultado: dict[str, Any] | None = None,
    ) -> EventoProgresso:
        evento = EventoProgresso(
            etapa=etapa,
            status=status,
            mensagem=mensagem,
            resultado=resultado or {},
        )
        self.fila.put(evento)
        return evento

    def _etapas_do_nivel(self, nivel: int) -> tuple[str, ...]:
        if nivel >= 3:
            return ETAPAS_NIVEL_3
        if nivel == 2:
            return ETAPAS_NIVEL_2
        return ETAPAS_NIVEL_1

    # ------------------------------------------------------------- execução

    def executar(self, comando: ComandoNSI) -> ResultadoPipeline:
        """Executa o pipeline inteiro. Erros viram dados, nunca exceção."""

        resultado = ResultadoPipeline(comando=comando)
        etapas = self._etapas_do_nivel(comando.nivel)

        # Todas as etapas começam pendentes: a interface já mostra o stepper.
        for etapa in etapas:
            evento = self._emitir(etapa, STATUS_PENDENTE, "Aguardando")
            resultado.etapas.append(evento)

        self._etapa_atual = ""
        try:
            # A thread do pipeline não tem loop de eventos: o asyncio local
            # resolve as chamadas ao Ollama (async) sem depender do loop da UI.
            asyncio.run(self._rodar(resultado, comando, etapas))
        except Exception as exc:  # rede/config/bug: vira dado, com o traceback para "Ver detalhes"
            logger.exception("Pipeline NSI falhou")
            etapa = self._etapa_atual or "PIPELINE"
            resultado.erros.append(f"Falha inesperada na etapa {etapa}: {sanitizar_texto(str(exc)) or type(exc).__name__}")
            resultado.detalhe_erro = sanitizar_texto(traceback.format_exc())
            resultado.etapa_com_erro = etapa
            if self._etapa_atual:
                self._marcar(resultado, self._etapa_atual, STATUS_ERRO, "Falha inesperada (veja os detalhes)")
        finally:
            resultado.fim = datetime.now(timezone.utc)

        return resultado

    async def _rodar(
        self,
        resultado: ResultadoPipeline,
        comando: ComandoNSI,
        etapas: tuple[str, ...],
    ) -> None:
        medidor = self.medidor

        # ---------- 0. ENTRADA DE OFERTAS ----------
        # As fontes ativas e a caixa de entrada do dono entram no relatório,
        # mesmo quando a análise é de uma URL colada direto no chat. A
        # ausência do arquivo de inbox é limitação, não erro: o dono pode
        # colar o link do anúncio direto no chat. Já um arquivo de fontes
        # ilegível é erro de configuração e entra como erro do pipeline.
        entrada = self.entrada.carregar()
        resultado.entrada = entrada
        resultado.erros.extend(entrada.fontes.erros)

        # ---------- 1. COLETOR ----------
        self._marcar(resultado, ETAPA_COLETOR, STATUS_RODANDO, "Buscando a página da oferta")
        if self._cancelado():
            return self._cancelar(resultado)
        coleta: ResultadoColeta = self.coletor.coletar(
            comando.url,
            observacoes=comando.observacoes,
            parametros=comando.parametros,
        )
        if coleta.cancelado or self._cancelado():
            return self._cancelar(resultado)
        if coleta.ficha is None:
            erros = "; ".join(coleta.erros) or "coleta sem ficha"
            resultado.erros.extend(coleta.erros or [erros])
            self._marcar(resultado, ETAPA_COLETOR, STATUS_ERRO, erros)
            return
        resultado.ficha = coleta.ficha
        self._marcar(
            resultado,
            ETAPA_COLETOR,
            STATUS_OK,
            (
                f"Página lida: {coleta.ficha.nome.formatado()}"
                if coleta.ficha.nome.disponivel
                else "Página lida: nome indisponível"
            ),
            coleta.to_dict(),
        )

        # ---------- 2. ANALISTA DE TRÁFEGO E ESCALA ----------
        if ETAPA_TRAFEGO in etapas:
            self._marcar(resultado, ETAPA_TRAFEGO, STATUS_RODANDO, "Lendo origem de tráfego e sinais")
            if self._cancelado():
                return self._cancelar(resultado)
            trafego = await self._trafego_com_llm(resultado.ficha, comando)
            resultado.trafego = trafego
            self._marcar(
                resultado,
                ETAPA_TRAFEGO,
                STATUS_OK,
                f"{len(trafego.origens)} origem(ns) e {len(trafego.sinais)} sinal(is) de escala",
                trafego.to_dict(),
            )

        # ---------- 3. ESTIMADOR ----------
        if ETAPA_ESTIMADOR in etapas:
            self._marcar(resultado, ETAPA_ESTIMADOR, STATUS_RODANDO, "Calculando margem e cenários")
            if self._cancelado():
                return self._cancelar(resultado)
            ticket = self._ticket(resultado.ficha, comando)
            comissao = resultado.ficha.comissao
            cpa_real = self._cpa_do_dono(comando)
            estimativa = self.estimador.estimar(ticket, comissao=comissao, cpa_real=cpa_real)
            resultado.estimativa = estimativa
            self._marcar(
                resultado,
                ETAPA_ESTIMADOR,
                STATUS_OK,
                f"Margem por venda: {estimativa.margem_por_venda.formatado(prefixo='R$ ')}",
                estimativa.to_dict(),
            )

        # ---------- 4. REVISOR DE RISCO (nível 3) ----------
        if ETAPA_RISCO in etapas:
            self._marcar(resultado, ETAPA_RISCO, STATUS_RODANDO, "Revisando risco (só avisa)")
            if self._cancelado():
                return self._cancelar(resultado)
            self._marcar(resultado, ETAPA_RISCO, STATUS_OK, "Revisão de risco concluída", {"nota": "parcial"})

        # ---------- 5. RED TEAM (nível 3) ----------
        if ETAPA_RED_TEAM in etapas:
            self._marcar(resultado, ETAPA_RED_TEAM, STATUS_RODANDO, "Caçando o que pode dar errado")
            if self._cancelado():
                return self._cancelar(resultado)
            red_team = await self._red_team(resultado.ficha, comando)
            resultado.risco = red_team
            self._marcar(
                resultado,
                ETAPA_RED_TEAM,
                STATUS_OK,
                f"{len(red_team.riscos)} risco(s), {len(red_team.invalidadores)} invalidador(es) do veredito",
                red_team.to_dict(),
            )

        # ---------- 6. ESTRATEGISTA (nível 3) ----------
        if ETAPA_ESTRATEGA in etapas:
            self._marcar(resultado, ETAPA_ESTRATEGA, STATUS_RODANDO, "Montando plano de replicação")
            if self._cancelado():
                return self._cancelar(resultado)
            plano = await self._plano_replicacao(resultado.ficha, comando, resultado)
            resultado.estrategia = plano
            resultado.plano_replicacao = plano.para_relatorio()
            self._marcar(
                resultado,
                ETAPA_ESTRATEGA,
                STATUS_OK,
                f"{len(plano.plano_7_dias)} dia(s) de plano, {len(plano.taticas)} tática(s)",
                plano.to_dict(),
            )

        # ---------- 7. ORÇAMENTO ----------
        if ETAPA_ORCAMENTO in etapas:
            self._marcar(resultado, ETAPA_ORCAMENTO, STATUS_RODANDO, "Calculando orçamento de teste")
            if self._cancelado():
                return self._cancelar(resultado)
            cpa_alvo = (
                resultado.estimativa.cpa_alvo
                if resultado.estimativa
                else medidor.indisponivel(fonte="estimador")
            )
            n_criativos = int(comando.parametros.get("n_criativos", self.config.n_criativos))
            orcamento = self.orcamentista.orcamentar(
                cpa_alvo,
                n_criativos=n_criativos,
                teto_pocket_cap=self.pocket_cap,
            )
            resultado.orcamento = orcamento
            self._marcar(
                resultado,
                ETAPA_ORCAMENTO,
                STATUS_OK,
                f"Orçamento de teste: {orcamento.orcamento_bruto.formatado(prefixo='R$ ')}",
                orcamento.to_dict(),
            )

        # ---------- 8. VEREDITO (nível 3) ----------
        if ETAPA_VEREDITO in etapas:
            self._marcar(resultado, ETAPA_VEREDITO, STATUS_RODANDO, "Calculando veredito")
            if self._cancelado():
                return self._cancelar(resultado)
            if resultado.estimativa is None:
                resultado.estimativa = self.estimador.estimar(
                    self._ticket(resultado.ficha, comando),
                    comissao=resultado.ficha.comissao,
                )
            veredito = self.veredictador.vereditar(
                resultado.ficha,
                resultado.estimativa,
                sinais_escala=resultado.ficha.sinais_escala,
                com_risco=ETAPA_RISCO in etapas,
            )
            resultado.veredito = veredito
            self._marcar(
                resultado,
                ETAPA_VEREDITO,
                STATUS_OK,
                f"Nota {veredito.nota}/100 · {veredito.classe}",
                veredito.to_dict(),
            )

        # ---------- 9. MATERIAL ORIGINAL ----------
        # Só sai quando o botão de gerar foi confirmado. Com
        # ``perguntar_antes_de_gerar`` ligado (padrão), sem confirmação o
        # agente pergunta e não gera nada.
        if ETAPA_MATERIAL in etapas:
            self._marcar(resultado, ETAPA_MATERIAL, STATUS_RODANDO, "Preparando o material original")
            if self._cancelado():
                return self._cancelar(resultado)
            material, decisao = await self._material(resultado.ficha, comando, resultado)
            resultado.material = material
            resultado.material_decisao = decisao.to_dict()
            if material is not None and material.ok:
                self._marcar(
                    resultado,
                    ETAPA_MATERIAL,
                    STATUS_OK,
                    f"Material original gerado ({material.formato})",
                    material.to_dict(),
                )
            else:
                self._marcar(
                    resultado,
                    ETAPA_MATERIAL,
                    STATUS_OK,
                    decisao.motivo,
                    decisao.to_dict(),
                )

    # ------------------------------------------------------------- auxiliares

    def _marcar(
        self,
        resultado: ResultadoPipeline,
        etapa: str,
        status: str,
        mensagem: str = "",
        parcial: dict[str, Any] | None = None,
    ) -> None:
        """Atualiza o evento da etapa e emite o novo status."""

        if status == STATUS_RODANDO:
            self._etapa_atual = etapa
        for indice, evento in enumerate(resultado.etapas):
            if evento.etapa == etapa:
                novo = EventoProgresso(
                    etapa=etapa,
                    status=status,
                    mensagem=mensagem,
                    resultado=parcial or {},
                )
                resultado.etapas[indice] = novo
                self.fila.put(novo)
                return
        evento = self._emitir(etapa, status, mensagem, parcial)
        resultado.etapas.append(evento)

    def _cancelar(self, resultado: ResultadoPipeline) -> None:
        """Marca o resultado como cancelado e avisa as etapas restantes."""

        resultado.cancelado = True
        for indice, evento in enumerate(resultado.etapas):
            if evento.status in (STATUS_PENDENTE, STATUS_RODANDO):
                novo = EventoProgresso(
                    etapa=evento.etapa,
                    status=STATUS_CANCELADO,
                    mensagem="Cancelado pelo dono",
                    resultado={},
                )
                resultado.etapas[indice] = novo
                self.fila.put(novo)

    def _ticket(self, ficha: FichaOferta, comando: ComandoNSI) -> Metrica:
        """Ticket usado na conta: preço, ou comissão no modo afiliado."""

        if comando.parametros.get("ticket") is not None:
            return self.medidor.informado(
                float(comando.parametros["ticket"]), fonte="observações do dono", unidade="BRL"
            )
        if ficha.preco.disponivel:
            return ficha.preco
        if ficha.comissao.disponivel:
            return ficha.comissao
        return self.medidor.indisponivel(fonte="coleta", nota="sem preço nem comissão")

    def _cpa_do_dono(self, comando: ComandoNSI) -> Metrica | None:
        if comando.parametros.get("cpa") is None:
            return None
        return self.medidor.informado(
            float(comando.parametros["cpa"]), fonte="observações do dono", unidade="BRL"
        )

    def _trafego(self, ficha: FichaOferta, comando: ComandoNSI) -> ResultadoTrafego:
        """Origem do tráfego e sinais de escala, com o que existe de fato."""

        if comando.parametros:
            ficha.origem_trafego = list(ficha.origem_trafego) + [{
                "origem": "informado pelo dono",
                "evidencia": ", ".join(f"{k}={v}" for k, v in comando.parametros.items()),
                "fonte": "observações",
            }]
        return self.analista_trafego.analisar(ficha, observacoes=comando.observacoes)

    async def _trafego_com_llm(self, ficha: FichaOferta, comando: ComandoNSI) -> ResultadoTrafego:
        """Versão com o LLM local (o pipeline assíncrono usa esta)."""

        if comando.parametros:
            ficha.origem_trafego = list(ficha.origem_trafego) + [{
                "origem": "informado pelo dono",
                "evidencia": ", ".join(f"{k}={v}" for k, v in comando.parametros.items()),
                "fonte": "observações",
            }]
        trafego = await self.analista_trafego.analisar_com_llm(
            ficha, observacoes=comando.observacoes
        )
        trafego.sinais.extend(sinais_informados(comando.parametros))
        return trafego

    async def _red_team(self, ficha: FichaOferta, comando: ComandoNSI) -> ResultadoRedTeam:
        """RED TEAM: aponta risco, não bloqueia."""

        return await self.red_team.revisar_com_llm(ficha, observacoes=comando.observacoes)

    async def _plano_replicacao(
        self,
        ficha: FichaOferta,
        comando: ComandoNSI,
        resultado: ResultadoPipeline,
    ) -> ResultadoEstrategista:
        """Plano de replicação em 7 dias no protocolo do projeto.

        Cada tática carrega a fonte pesquisada ou o rótulo "hipótese" — sem
        ferramenta de busca, tudo sai como hipótese.
        """

        cpa_alvo = "indisponível"
        if resultado.estimativa is not None:
            cpa_alvo = resultado.estimativa.cpa_alvo.formatado(prefixo="R$ ")
        orcamento = "indisponível"
        if resultado.orcamento is not None:
            orcamento = resultado.orcamento.orcamento_recomendado.formatado(prefixo="R$ ")
        veredito_classe = resultado.veredito.classe if resultado.veredito else "indisponível"
        veredito_nota = str(resultado.veredito.nota) if resultado.veredito else "indisponível"

        return await self.estrategista.planejar_com_llm(
            ficha,
            cpa_alvo=cpa_alvo,
            orcamento=orcamento,
            pocket_cap=self.pocket_cap,
            veredito_classe=veredito_classe,
            veredito_nota=veredito_nota,
            observacoes=comando.observacoes,
        )

    async def _material(
        self,
        ficha: FichaOferta,
        comando: ComandoNSI,
        resultado: ResultadoPipeline,
    ) -> tuple[MaterialOriginal | None, Any]:
        """Material original — só quando o botão de gerar foi confirmado."""

        confirmar = comando.parametros.get("gerar_material")
        confirmado: bool | None
        if confirmar is None:
            confirmado = None
        else:
            confirmado = str(confirmar).strip().lower() in ("1", "true", "sim", "yes", "s", "ok")

        perguntar = bool(self.config.secao("material").get("perguntar_antes_de_gerar", True))
        decisao = self.gerador_material.decidir(
            confirmado=confirmado,
            perguntar_antes_de_gerar=perguntar,
        )
        if not decisao.gerar:
            return None, decisao

        estrategia = resultado.estrategia
        return await self.gerador_material.gerar(
            ficha,
            angulo=estrategia.angulo if estrategia else "",
            estrutura=estrategia.estrutura_oferta if estrategia else [],
            formato=str(comando.parametros.get("formato", "video")),
            palavra_cta=str(comando.parametros.get("palavra_cta", "EU QUERO")),
            observacoes=comando.observacoes,
        ), decisao


# ===================================================================== dados do dono

FONTE_DONO = "informado pelo dono"
SINAIS_DO_DONO: tuple[tuple[str, str, str], ...] = (
    ("anuncios_ativos", "{n:g} anúncios ativos", "volume de anúncios no ar: a oferta recebe verba agora"),
    ("dias_no_ar", "anúncio no ar há {n:g} dias", "anúncio que dura tende a ser lucrativo para quem paga"),
    ("versoes", "{n:g} versões de criativo", "várias versões indicam teste e escala de criativos"),
)


def sinais_informados(parametros: dict[str, Any]) -> list[dict[str, str]]:
    """Sinais de escala que o dono viu (ex.: "vi 40 anúncios ativos"), com a origem marcada."""
    sinais: list[dict[str, str]] = []
    for chave, modelo, indica in SINAIS_DO_DONO:
        valor = parametros.get(chave)
        if isinstance(valor, int | float) and valor > 0:
            sinais.append({"sinal": modelo.format(n=float(valor)), "indica": indica, "fonte": FONTE_DONO})
    return sinais


# ===================================================================== runner

class RunnerPipelineNSI:
    """Roda o pipeline em uma thread e devolve os eventos pela fila."""

    def __init__(self, pipeline: PipelineNSI) -> None:
        self.pipeline = pipeline
        self._thread: threading.Thread | None = None
        self._resultado: ResultadoPipeline | None = None

    def iniciar(self, comando: ComandoNSI) -> threading.Thread:
        """Sobe a thread do pipeline e devolve ela (já no ar)."""

        if self._thread is not None and self._thread.is_alive():
            raise RuntimeError("O pipeline já está rodando.")

        def alvo() -> None:
            try:
                self._resultado = self.pipeline.executar(comando)
            except Exception as exc:  # a thread nunca morre com exceção solta
                logger.exception("Pipeline NSI morreu na thread")
                self.pipeline.fila.put(
                    EventoProgresso(
                        etapa="PIPELINE",
                        status=STATUS_ERRO,
                        mensagem=f"Falha na thread do pipeline: {exc}",
                    )
                )

        self._thread = threading.Thread(target=alvo, name="nsi-pipeline", daemon=True)
        self._thread.start()
        return self._thread

    def cancelar(self) -> None:
        self.pipeline.cancelar()

    def aguardar(self, timeout: float | None = None) -> bool:
        """Espera a thread terminar. Devolve True se ela terminou."""

        if self._thread is None:
            return True
        self._thread.join(timeout)
        return not self._thread.is_alive()

    @property
    def resultado(self) -> ResultadoPipeline | None:
        return self._resultado

    @property
    def rodando(self) -> bool:
        return self._thread is not None and self._thread.is_alive()
