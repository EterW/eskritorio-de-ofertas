"""Pipeline local de ofertas: coleta simulada, validação e cálculo de score.

Este módulo implementa a Fase 2 do ESCRITÓRIO DE OFERTAS. Ele não faz
requisições externas: o ``OfferCollector`` recebe uma lista de ofertas
fornecidas por conectores, valida cada uma contra o schema e calcula um score
transparente. O mesmo código serve para dados reais (quando o conector existir)
e para a simulação offline usada nos testes.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlmodel import Session, select

from ..dados.models import Offer
from ..dados.repository import Repository

# Faixas de ticket usadas pelo relatório do Funil.
TICKET_BANDS: dict[str, tuple[float, float]] = {
    "low_ticket": (0.0, 50.0),
    "mid_ticket": (50.0, 200.0),
    "high_ticket": (200.0, float("inf")),
}

# Pesos do score. Somam 100; ficam expostos para o relatório de transparência.
SCORE_WEIGHTS: dict[str, int] = {
    "comissao": 30,
    "preco": 20,
    "afiliado": 20,
    "regiao": 15,
    "sinais": 15,
}


class OfferCandidate(BaseModel):
    """Oferta recebida de um conector, ainda sem validação."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    name: str = Field(min_length=3, max_length=160)
    niche: str = Field(min_length=2, max_length=80)
    price: float = Field(ge=0.0, le=1_000_000.0)
    commission: float = Field(ge=0.0, le=1_000_000.0)
    platform: str = Field(default="", max_length=80)
    affiliate_status: str = Field(default="DESCONHECIDO", max_length=40)
    region: str = Field(default="", max_length=80)
    source_url: str = Field(default="", max_length=500)
    ticket_band: str = Field(default="low_ticket", max_length=30)
    signals: list[str] = Field(default_factory=list, max_length=20)
    commission_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    extra: dict[str, Any] = Field(default_factory=dict)

    @field_validator("ticket_band")
    @classmethod
    def _validate_ticket_band(cls, value: str) -> str:
        normalized = value.strip().lower().replace("-", "_").replace(" ", "_")
        if normalized not in TICKET_BANDS:
            raise ValueError(f"ticket_band inválido: {value}")
        return normalized

    @field_validator("affiliate_status")
    @classmethod
    def _validate_affiliate_status(cls, value: str) -> str:
        normalized = value.strip().upper().replace(" ", "_")
        allowed = {"DESCONHECIDO", "ATIVO", "INATIVO", "PENDENTE", "BLOQUEADO"}
        if normalized not in allowed:
            raise ValueError(f"affiliate_status inválido: {value}")
        return normalized

    @property
    def estimated_payout(self) -> float:
        """Comissão estimada com base no preço quando a taxa não foi informada."""

        if self.commission_rate > 0:
            return round(self.price * self.commission_rate, 2)
        return round(self.commission, 2)


@dataclass(slots=True)
class ValidationResult:
    """Resultado da validação de uma oferta, com motivo objetivo."""

    candidate: OfferCandidate
    valid: bool
    score: int
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        if self.valid and self.score >= 70:
            return "VALIDADA"
        if self.valid:
            return "ENCONTRADA"
        return "REJEITADA"


class OfferScorer:
    """Calcula score 0-100 de forma determinística e explicável."""

    def __init__(self, weights: dict[str, int] | None = None) -> None:
        self.weights = dict(weights or SCORE_WEIGHTS)

    def score(self, candidate: OfferCandidate) -> tuple[int, list[str], list[str]]:
        reasons: list[str] = []
        warnings: list[str] = []
        points = 0.0
        total = float(sum(self.weights.values())) or 1.0

        # Comissão: 30 pontos, proporcional até 30% de comissão.
        rate = candidate.commission_rate
        if rate <= 0 and candidate.price > 0:
            rate = candidate.commission / candidate.price
        if rate > 0:
            commission_points = self.weights["comissao"] * min(1.0, rate / 0.30)
            points += commission_points
            reasons.append(f"comissão {rate * 100:.1f}% (+{commission_points:.0f})")
        else:
            warnings.append("comissão não informada")

        # Preço: 20 pontos, melhor na faixa mid_ticket.
        band = candidate.ticket_band
        low, high = TICKET_BANDS[band]
        if low <= candidate.price < high:
            price_points = float(self.weights["preco"])
            if band == "mid_ticket":
                reasons.append(f"preço na faixa ideal ({candidate.price:.2f}) (+{price_points:.0f})")
            else:
                price_points = self.weights["preco"] * 0.7
                reasons.append(f"preço na faixa {band} (+{price_points:.0f})")
            points += price_points
        else:
            warnings.append("preço fora da faixa declarada")

        # Afiliado: 20 pontos quando o programa está ativo.
        if candidate.affiliate_status == "ATIVO":
            points += self.weights["afiliado"]
            reasons.append(f"programa de afiliado ativo (+{self.weights['afiliado']})")
        elif candidate.affiliate_status == "DESCONHECIDO":
            warnings.append("status de afiliado desconhecido")

        # Região: 15 pontos quando há região-alvo definida.
        if candidate.region:
            points += self.weights["regiao"]
            reasons.append(f"região-alvo definida: {candidate.region} (+{self.weights['regiao']})")
        else:
            warnings.append("região não definida")

        # Sinais: 15 pontos, 5 por sinal confirmado (máx. 3 sinais).
        confirmed = min(len(candidate.signals), 3)
        if confirmed:
            signal_points = self.weights["sinais"] * confirmed / 3.0
            points += signal_points
            reasons.append(f"{confirmed} sinal(is) confirmado(s) (+{signal_points:.0f})")
        else:
            warnings.append("nenhum sinal confirmado")

        final = int(round(min(100.0, max(0.0, points / total * 100.0))))
        return final, reasons, warnings


class OfferValidator:
    """Aplica regras mínimas de qualidade antes de persistir uma oferta."""

    def __init__(self, scorer: OfferScorer | None = None) -> None:
        self.scorer = scorer or OfferScorer()

    def validate(self, candidate: OfferCandidate) -> ValidationResult:
        reasons: list[str] = []
        warnings: list[str] = []
        valid = True

        if not candidate.source_url:
            warnings.append("sem URL de origem para conferência manual")
        if candidate.price <= 0:
            warnings.append("preço zerado")
        if candidate.commission <= 0 and candidate.commission_rate <= 0:
            warnings.append("sem comissão informada")

        score, score_reasons, score_warnings = self.scorer.score(candidate)
        reasons.extend(score_reasons)
        warnings.extend(score_warnings)

        # Bloqueios duros: nome genérico ou sem nicho não entram no pipeline.
        if candidate.niche.strip().lower() in {"", "geral", "desconhecido"}:
            valid = False
            reasons.append("nicho ausente ou genérico")
        if len(candidate.name.strip()) < 3:
            valid = False
            reasons.append("nome inválido")

        return ValidationResult(
            candidate=candidate,
            valid=valid,
            score=score,
            reasons=reasons,
            warnings=warnings,
        )


@dataclass(slots=True)
class PipelineReport:
    """Resumo do pipeline para o painel e para o relatório em disco."""

    total: int = 0
    validated: int = 0
    rejected: int = 0
    best_offer_id: str | None = None
    best_score: int = 0
    generated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    details: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "validated": self.validated,
            "rejected": self.rejected,
            "best_offer_id": self.best_offer_id,
            "best_score": self.best_score,
            "generated_at": self.generated_at.isoformat(),
            "details": self.details,
        }


class OfferCollector:
    """Recebe ofertas de conectores, valida e persiste no SQLite local."""

    def __init__(self, repository: Repository, validator: OfferValidator | None = None) -> None:
        self.repository = repository
        self.validator = validator or OfferValidator()

    @staticmethod
    def make_offer_id(candidate: OfferCandidate) -> str:
        """ID estável: mesma oferta do mesmo conector vira o mesmo registro."""

        seed = f"{candidate.name.lower().strip()}|{candidate.niche.lower().strip()}|{candidate.source_url.strip()}"
        digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]
        return f"oferta-{digest}"

    def collect(
        self,
        candidates: Iterable[OfferCandidate | dict[str, Any]],
        *,
        source: str = "SIMULACAO",
    ) -> PipelineReport:
        report = PipelineReport()
        for raw in candidates:
            report.total += 1
            try:
                candidate = (
                    raw if isinstance(raw, OfferCandidate) else OfferCandidate.model_validate(raw)
                )
            except Exception as exc:  # validação de entrada protege o pipeline
                report.rejected += 1
                report.details.append(
                    {
                        "status": "REJEITADA",
                        "name": str(raw.get("name", "desconhecida") if isinstance(raw, dict) else "desconhecida"),
                        "score": 0,
                        "reasons": [],
                        "warnings": [f"entrada inválida: {exc}"],
                        "source": source,
                    }
                )
                continue

            result = self.validator.validate(candidate)
            offer = self._build_offer(candidate, result, source)
            offer_id = offer.id
            self.repository.upsert_offer(offer)

            if result.valid:
                report.validated += 1
                if result.score > report.best_score:
                    report.best_score = result.score
                    report.best_offer_id = offer_id
            else:
                report.rejected += 1

            report.details.append(
                {
                    "id": offer_id,
                    "name": candidate.name,
                    "niche": candidate.niche,
                    "status": result.status,
                    "score": result.score,
                    "reasons": result.reasons,
                    "warnings": result.warnings,
                    "estimated_payout": candidate.estimated_payout,
                    "price": candidate.price,
                    "source": source,
                }
            )
        return report

    def _build_offer(
        self,
        candidate: OfferCandidate,
        result: ValidationResult,
        source: str,
    ) -> Offer:
        now = datetime.now(timezone.utc)
        offer = Offer(
            id=self.make_offer_id(candidate),
            name=candidate.name,
            niche=candidate.niche,
            ticket_band=candidate.ticket_band,
            price=candidate.price,
            commission=candidate.estimated_payout,
            platform=candidate.platform or source,
            affiliate_status=candidate.affiliate_status,
            status=result.status,
            score=result.score,
            region=candidate.region,
            source_url=candidate.source_url,
            source_checked_at=now,
            found_at=now,
        )
        if result.valid and result.score >= 70:
            offer.verified_at = now
        return offer

    def list_offers(self, limit: int = 50) -> list[Offer]:
        """Ofertas ordenadas por score, do melhor para o pior.

        Os objetos são convertidos para dicts e devolvidos como cópias
        desacopladas, evitando ``DetachedInstanceError`` no uso posterior.
        """

        with Session(self.repository.engine) as session:
            statement = (
                select(Offer)
                .where(Offer.status != "REJEITADA")
                .order_by(Offer.score.desc(), Offer.found_at.desc())
                .limit(limit)
            )
            rows = list(session.exec(statement))
            # ``model_dump`` materializa todos os campos (inclusive datetimes)
            # antes de a sessão fechar, evitando acesso lazy em objeto solto.
            snapshots: list[Offer] = []
            for row in rows:
                data = dict(row.model_dump())
                snapshots.append(Offer(**data))
            return snapshots


def simulate_candidates(count: int = 8, seed: int = 20261125) -> list[OfferCandidate]:
    """Gera ofertas simuladas e claramente marcadas como demonstração."""

    import random

    rng = random.Random(seed)
    templates = [
        ("Curso de Excel do zero", "educacao", 47.0, 0.20, "ATIVO", "BR"),
        ("Planner financeiro anual", "organizacao", 29.9, 0.25, "ATIVO", "BR"),
        ("Ebook Keto 30 dias", "saude", 39.9, 0.15, "DESCONHECIDO", "BR"),
        ("Mentoria carreira", "carreira", 197.0, 0.30, "ATIVO", "BR"),
        ("Kit skincare religioso", "beleza", 89.9, 0.12, "ATIVO", "US"),
        ("Curso de marketing digital", "marketing", 149.0, 0.22, "ATIVO", "BR"),
        ("Material de costura", "hobby", 55.0, 0.18, "PENDENTE", "BR"),
        ("App de meditação", "bem-estar", 19.9, 0.30, "ATIVO", "US"),
    ]
    candidates: list[OfferCandidate] = []
    for index in range(max(0, count)):
        name, niche, price, rate, affiliate, region = templates[index % len(templates)]
        price = round(price * rng.uniform(0.85, 1.15), 2)
        band = "low_ticket" if price < 50 else "mid_ticket" if price < 200 else "high_ticket"
        signals = ["ctr_alto"] if rng.random() > 0.35 else []
        if rng.random() > 0.6:
            signals.append("urgencia")
        candidates.append(
            OfferCandidate(
                name=f"{name} [SIMULADO]",
                niche=niche,
                price=price,
                commission=round(price * rate, 2),
                commission_rate=rate,
                platform="SIMULACAO",
                affiliate_status=affiliate,
                region=region,
                source_url=f"simulacao://oferta/{index}",
                ticket_band=band,
                signals=signals,
            )
        )
    return candidates
