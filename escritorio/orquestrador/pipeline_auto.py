"""Rodada automática do pipeline de ofertas, com cada etapa medida.

coleta → filtragem → validação/compliance → score → análise da IA → oferta pronta

- As durações reais vão para a tabela ``DuracaoEtapa`` (base da previsão).
- O pipeline usa anúncios REAIS (CollectedAd/NicheSignal) quando existem.
  Se não houver nenhum real, usa SIMULADOS como fallback.
- A análise da IA é opcional: sem IA disponível a etapa fica "pulada" com o motivo.
  Números no veredito da IA só passam se estiverem nos dados da oferta.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from ..config.settings import Settings
from ..dados.models import CollectedAd, NicheSignal
from ..dados.repository import Repository
from ..ia.provedores.base import NOMES_CURTOS
from .offers import OfferCandidate, OfferCollector, simulate_candidates
from .previsao import RodadaPipeline, estimar_rodada, montar_contador

logger = logging.getLogger(__name__)

SCORE_PRONTA = 70  # mesma régua do status VALIDADA
_NUMERO = re.compile(r"\d+(?:[.,]\d+)?")

SCHEMA_VEREDITO = {
    "type": "object",
    "properties": {"veredito": {"type": "string", "minLength": 3, "maxLength": 220}},
    "required": ["veredito"],
    "additionalProperties": False,
}


def fontes_configuradas(settings: Settings) -> list[str]:
    fontes = []
    if settings.meta_access_token:
        fontes.append("Meta Ads")
    if settings.hotmart_client_id and settings.hotmart_client_secret:
        fontes.append("Hotmart")
    if settings.coletores_publicos_habilitados:
        fontes.append("coletores públicos")
    return fontes


def aviso_fonte(settings: Settings, *, tem_real: bool = False) -> str:
    """Aviso do contador: mostra se há ofertas reais ou só simuladas."""
    fontes = fontes_configuradas(settings)
    if tem_real:
        return f"Ofertas reais de: {', '.join(fontes) if fontes else 'coletores'}"
    if not fontes:
        return "Sem fonte real: a 1ª oferta será SIMULADA"
    return f"{' e '.join(fontes)} aguardando coleta: próxima oferta pode ser SIMULADA"


@dataclass(slots=True)
class RealCandidateGroup:
    """Grupo de anúncios reais do mesmo anunciante/produto, convertido para OfferCandidate."""
    candidate: OfferCandidate
    source: str  # meta, hotmart, tiktok, etc.
    advertiser: str
    ad_count: int
    days_running: int
    niche_signal: NicheSignal | None
    evidence_urls: list[str]


def _group_real_ads(ads: list[CollectedAd]) -> dict[str, list[CollectedAd]]:
    """Agrupa anúncios por (anunciante, nicho) para detectar escala."""
    groups: dict[str, list[CollectedAd]] = {}
    for ad in ads:
        key = f"{ad.advertiser}|{ad.niche}"
        groups.setdefault(key, []).append(ad)
    return groups


def _advertiser_days_running(ads: list[CollectedAd]) -> int:
    """Estima dias no ar pelo anúncio mais antigo do grupo."""
    if not ads:
        return 0
    oldest = min(ad.collected_at for ad in ads)
    delta = datetime.now(timezone.utc) - oldest
    return max(1, delta.days)


def _build_real_candidate(
    advertiser: str,
    niche: str,
    ads: list[CollectedAd],
    niche_signals: list[NicheSignal],
) -> RealCandidateGroup:
    """Constrói OfferCandidate a partir de anúncios reais agrupados."""
    # Pega o anúncio "principal" (mais completo)
    main_ad = max(ads, key=lambda a: len(a.hook) + len(a.cta) + len(a.scale_signal))
    
    # Evidências
    ad_count = len(ads)
    days_running = _advertiser_days_running(ads)
    source = main_ad.source
    
    # Sinais de nicho correspondentes
    niche_signal = None
    for ns in niche_signals:
        if ns.niche.lower() == niche.lower():
            niche_signal = ns
            break
    
    # Estima ticket/comissão baseada nos anúncios
    ticket_estimates = [a.ticket_estimate for a in ads if a.ticket_estimate > 0]
    avg_ticket = sum(ticket_estimates) / len(ticket_estimates) if ticket_estimates else 0.0
    
    # Preço: usa ticket médio se disponível, senão 0 (será warning no validador)
    price = avg_ticket if avg_ticket > 0 else 0.0
    
    # Comissão: assume 30% se não há dado (warning no validador)
    commission_rate = 0.30
    commission = round(price * commission_rate, 2) if price > 0 else 0.0
    
    # Sinais confirmados baseados na evidência
    signals: list[str] = []
    if ad_count >= 3:
        signals.append(f"{ad_count}_ads_ativos")
    if days_running >= 7:
        signals.append(f"{days_running}d_no_ar")
    if niche_signal and niche_signal.heat_score >= 50:
        signals.append("nich_quente")
    if any(a.format for a in ads):
        formats = set(a.format for a in ads if a.format)
        signals.append(f"formatos:{','.join(formats)}")
    
    # URLs de evidência
    evidence_urls = []
    for a in ads[:3]:
        if a.ad_url:
            evidence_urls.append(a.ad_url)
        elif a.lp_url:
            evidence_urls.append(a.lp_url)
    
    # source_url principal
    source_url = evidence_urls[0] if evidence_urls else f"{source}://{advertiser}|{niche}"
    
    # Band do ticket
    if price >= 200:
        ticket_band = "high_ticket"
    elif price >= 50:
        ticket_band = "mid_ticket"
    else:
        ticket_band = "low_ticket"
    
    candidate = OfferCandidate(
        name=f"{main_ad.hook[:80] or advertiser} · {niche}",
        niche=niche,
        price=price,
        commission=commission,
        commission_rate=commission_rate,
        platform=source,
        affiliate_status="DESCONHECIDO",
        region="BR",
        source_url=source_url,
        ticket_band=ticket_band,
        signals=signals,
        extra={
            "real_source": source,
            "real_advertiser": advertiser,
            "real_ad_count": ad_count,
            "real_days_running": days_running,
            "real_evidence_urls": evidence_urls,
            "real_niche_heat": niche_signal.heat_score if niche_signal else 0.0,
        },
    )
    
    return RealCandidateGroup(
        candidate=candidate,
        source=source,
        advertiser=advertiser,
        ad_count=ad_count,
        days_running=days_running,
        niche_signal=niche_signal,
        evidence_urls=evidence_urls,
    )


def _collect_real_candidates(
    repository: Repository,
    max_groups: int = 8,
) -> list[RealCandidateGroup]:
    """Busca anúncios reais do banco, agrupa por anunciante/nicho e converte para candidatos."""
    ads = repository.get_real_candidates(limit=max_groups * 3)
    if not ads:
        return []
    
    niche_signals = repository.get_niche_signals_for_scoring()
    groups = _group_real_ads(ads)
    
    # Ordena grupos por evidência: mais anúncios + mais dias no ar + niche quente
    def group_score(group_ads: list[CollectedAd]) -> float:
        ad_count = len(group_ads)
        days = _advertiser_days_running(group_ads)
        niche = group_ads[0].niche
        heat = 0.0
        for ns in niche_signals:
            if ns.niche.lower() == niche.lower():
                heat = ns.heat_score
                break
        return ad_count * 2.0 + days * 1.5 + heat * 0.1
    
    sorted_groups = sorted(groups.values(), key=group_score, reverse=True)
    
    candidates: list[RealCandidateGroup] = []
    for group_ads in sorted_groups[:max_groups]:
        advertiser = group_ads[0].advertiser
        niche = group_ads[0].niche
        candidates.append(_build_real_candidate(advertiser, niche, group_ads, niche_signals))
    
    return candidates


def numeros_permitidos(oferta: dict[str, Any]) -> set[str]:
    permitidos = {"100"}
    for chave in ("score", "price", "commission"):
        v = oferta.get(chave)
        if v is None:
            continue
        v = float(v)
        permitidos |= {str(int(v)), f"{v:.2f}", f"{v:.2f}".replace(".", ","), f"{v:.1f}",
                       f"{v:.1f}".replace(".", ",")}
    for razao in oferta.get("reasons") or []:
        permitidos |= set(_NUMERO.findall(str(razao)))
    return permitidos


def veredito_honesto(texto: str, oferta: dict[str, Any]) -> bool:
    permitidos = numeros_permitidos(oferta)
    return all(n in permitidos for n in _NUMERO.findall(texto))


class PipelineAutomatico:
    """Executa rodadas e monta o contador. Sem thread própria: roda no loop do orquestrador."""

    def __init__(
        self,
        repository: Repository,
        collector: OfferCollector,
        settings: Settings,
        emit: Callable[[str, dict[str, Any]], None],
        *,
        carteira: Callable[[], Any] = lambda: None,
        pausado: Callable[[], bool] = lambda: False,
        relogio: Callable[[], float] = time.time,
        rng: random.Random | None = None,
    ) -> None:
        self.repository = repository
        self.collector = collector
        self.settings = settings
        self.emit = emit
        self.carteira = carteira
        self.pausado = pausado
        self.relogio = relogio
        self.rng = rng or random.Random()
        self.rodada: RodadaPipeline | None = None
        self.rodadas = 0
        self.primeira_pronta = False
        self.proxima_rodada_em: float | None = None
        self._acordar = asyncio.Event()
        self._ultima_tem_real: bool = False  # última rodada teve dados reais

    # ------------------------------------------------------------- contador

    def contador(self) -> dict[str, Any]:
        return montar_contador(
            self.rodada,
            agora=self.relogio(),
            primeira_pronta=self.primeira_pronta,
            pausado=self.pausado(),
            proxima_rodada_em=self.proxima_rodada_em,
            aviso_fonte=aviso_fonte(self.settings, tem_real=self._ultima_tem_real),
        )

    # ------------------------------------------------------------- loop

    def intervalo_s(self) -> float:
        minimo = max(1, int(getattr(self.settings, "rodada_intervalo_min", 3)))
        maximo = max(minimo, int(getattr(self.settings, "rodada_intervalo_max", 8)))
        return self.rng.uniform(minimo, maximo) * 60

    async def loop(self) -> None:
        try:
            while True:
                await self._esperar_sem_pausa()
                try:
                    await self.executar_rodada()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("Rodada do pipeline falhou")
                if self.proxima_rodada_em is None:
                    self.proxima_rodada_em = self.relogio() + self.intervalo_s()
                await self._esperar_proxima()
        except asyncio.CancelledError:
            pass

    async def _esperar_sem_pausa(self) -> None:
        while self.pausado():
            await asyncio.sleep(1.0)

    async def _esperar_proxima(self) -> None:
        """Espera até a próxima rodada; o tempo pausado não conta."""
        self._acordar.clear()
        while self.proxima_rodada_em is not None:
            if self.pausado():
                inicio = self.relogio()
                await self._esperar_sem_pausa()
                self.proxima_rodada_em += self.relogio() - inicio
                continue
            falta = self.proxima_rodada_em - self.relogio()
            if falta <= 0:
                return
            try:
                await asyncio.wait_for(self._acordar.wait(), timeout=min(falta, 1.0))
                return  # acordado de propósito
            except TimeoutError:
                continue

    def acordar(self) -> None:
        self._acordar.set()

    # ------------------------------------------------------------- rodada

    async def _latencia_ia_ms(self) -> float:
        carteira = self.carteira()
        if carteira is None:
            return 0.0
        pid = carteira.ultimo_provedor or await carteira.alternativa_disponivel()
        if pid is None:
            return 0.0
        info = await carteira.obter_estado_provedor(pid)
        return float(info.latencia_media_ms) if info is not None else 0.0

    def _fim(self, rodada: RodadaPipeline, etapa: str, *, estado: str = "feita", motivo: str = "") -> None:
        duracao = rodada.concluir(etapa, self.relogio(), estado=estado, motivo=motivo)
        if estado == "feita":
            self.repository.registrar_duracao_etapa(etapa, duracao)

    async def executar_rodada(self, quantidade: int = 8) -> dict[str, Any] | None:
        """Roda as 5 etapas. Devolve a oferta pronta (ou None).
        
        Usa candidatos REAIS (CollectedAd do banco) se existirem.
        Fallback para SIMULADOS apenas se não houver nenhum real.
        """
        estimativas = estimar_rodada(self.repository.historico_etapas(), self.settings.previsao_padrao_s,
                                     latencia_ia_ms=await self._latencia_ia_ms())
        self.rodadas += 1
        rodada = RodadaPipeline(estimativas, numero=self.rodadas, inicio=self.relogio())
        self.rodada = rodada
        self.proxima_rodada_em = None

        # 1. Coleta: tenta candidatos REAIS primeiro
        rodada.iniciar("coleta", self.relogio())
        real_groups = await asyncio.to_thread(_collect_real_candidates, self.repository, quantidade)
        
        if real_groups:
            # Tem dados reais: usa eles
            candidatos = [g.candidate for g in real_groups]
            source_label = "REAL"
            tem_real = True
            # Marca anúncios como processados
            for g in real_groups:
                # Os anúncios já foram marcados como processados pelo TendenciasReal
                # Mas podemos registrar a origem para o toast/contador
                pass
        else:
            # Fallback: simulação
            semente = self.rng.randrange(1, 2**31)
            brutos = await asyncio.to_thread(simulate_candidates, quantidade, semente)
            candidatos = [
                c.model_copy(update={"source_url": f"simulacao://rodada/{semente}/oferta/{i}"})
                for i, c in enumerate(brutos)
            ]
            source_label = "SIMULACAO"
            tem_real = False
        
        self._fim(rodada, "coleta")

        # 2. Filtragem: entrada válida e ainda não analisada.
        rodada.iniciar("filtragem", self.relogio())
        existentes = {o.id for o in self.collector.list_offers(limit=500)}
        filtrados: list[OfferCandidate] = []
        for c in candidatos:
            try:
                c = OfferCandidate.model_validate(c.model_dump())
            except Exception:
                continue
            if self.collector.make_offer_id(c) not in existentes:
                filtrados.append(c)
        self._fim(rodada, "filtragem")

        # 3. Validação/compliance: regras duras do validador.
        rodada.iniciar("validacao", self.relogio())
        validos = [c for c in filtrados if self.collector.validator.validate(c).valid]
        self._fim(rodada, "validacao")

        # 4. Score + gravação.
        rodada.iniciar("score", self.relogio())
        relatorio = self.collector.collect(validos, source=source_label)
        prontas = [d for d in relatorio.details if d.get("status") == "VALIDADA"]
        melhor = max(prontas, key=lambda d: d.get("score", 0)) if prontas else None
        self._fim(rodada, "score")
        if relatorio.total:
            texto = f"{relatorio.total} oferta(s) nova(s)"
            if melhor:
                texto += f", melhor score {int(melhor['score'])}"
            self.emit("entrega", {"de": "minerador", "para": "verificador", "texto": texto})

        # 5. Análise da IA (opcional).
        veredito = ""
        if melhor is None:
            rodada.iniciar("analise_ia", self.relogio())
            self._fim(rodada, "analise_ia", estado="pulada", motivo=f"nenhuma oferta passou de {SCORE_PRONTA}")
        else:
            veredito = await self._analisar(rodada, melhor)

        rodada.concluida = True
        # Agenda a próxima antes de avisar: o contador vira "Próxima oferta em" sem piscar.
        self.proxima_rodada_em = self.relogio() + self.intervalo_s()
        self._ultima_tem_real = tem_real
        if melhor is None:
            return None
        
        simulada = not tem_real
        # Extrai fonte do melhor candidato
        fonte = melhor.get("source", "DESCONHECIDA")
        if isinstance(melhor.get("extra"), dict):
            fonte = melhor["extra"].get("real_source", fonte)
        
        oferta = {"id": melhor.get("id"), "nome": melhor.get("name"), "score": int(melhor.get("score", 0)),
                  "veredito": veredito, "primeira": not self.primeira_pronta, "simulada": simulada, "fonte": fonte}
        self.primeira_pronta = True
        self.emit("oferta_pronta", oferta)
        if veredito:
            self.emit("entrega", {"de": "verificador", "para": "diretor", "texto": veredito})
            self.repository.add_agent_log("verificador", f"Veredito da IA sobre {oferta['nome']}: {veredito}")
        return oferta

    async def _analisar(self, rodada: RodadaPipeline, melhor: dict[str, Any]) -> str:
        rodada.iniciar("analise_ia", self.relogio())
        carteira = self.carteira()
        pid = await carteira.alternativa_disponivel() if carteira is not None else None
        if carteira is None or pid is None:
            self._fim(rodada, "analise_ia", estado="pulada", motivo="sem IA disponível agora")
            return ""
        rodada.motivo("analise_ia", f"aguardando {NOMES_CURTOS.get(pid, pid)} responder")
        dados = {k: melhor.get(k) for k in ("name", "niche", "price", "score", "estimated_payout", "reasons",
                                             "warnings")}
        sistema = ("Você é o Verificador de um escritório de ofertas de afiliado. Em UMA frase curta em "
                   "português, diga se vale testar a oferta e por quê. Não invente números: use só os dados. "
                   'Responda em JSON: {"veredito": "..."}')
        try:
            resposta = await carteira.escolher_e_executar(
                [{"role": "user", "content": json.dumps(dados, ensure_ascii=False)}],
                sistema=sistema, max_tokens=160, json_schema=SCHEMA_VEREDITO, timeout=60, tarefa="classificacao",
            )
            texto = str(json.loads(resposta.texto).get("veredito", "")).strip()
        except Exception as exc:
            self._fim(rodada, "analise_ia", estado="erro", motivo=str(exc)[:140])
            return ""
        oferta_dados = {"score": melhor.get("score"), "commission": melhor.get("estimated_payout"),
                        "price": melhor.get("price"), "reasons": melhor.get("reasons")}
        if not texto or not veredito_honesto(texto, oferta_dados):
            logger.info("Veredito da IA descartado (número fora dos dados): %r", texto)
            self._fim(rodada, "analise_ia", estado="erro", motivo="a IA citou número que não está nos dados")
            return ""
        self._fim(rodada, "analise_ia")
        return texto
