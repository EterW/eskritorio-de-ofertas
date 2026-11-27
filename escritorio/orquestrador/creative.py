"""Criativos originais e checagem de compliance.

O Clonador nunca copia texto, imagem, voz, marca ou depoimento de terceiros.
Ele reconstrói apenas a *estrutura* (gancho, problema, benefício, prova, CTA)
usando dados confirmados da própria oferta, e marca tudo como rascunho que
passa pela revisão do agente Compliance antes de ser usado.

O Compliance verifica pontos objetivos: uso de promessa de ganho, menção a
terceiros sem autorização, linguagem de bloqueio por scarcity e texto muito
próximo de uma referência fornecida.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Sequence

PROMISE_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\brenda\s+(de\s+)?r\$\s*\d", "promessa de renda específica"),
    (r"\bganhe\s+r\$\s*\d", "promessa de ganho"),
    (r"\b(lucro|ganho)\s+(garantido|certeiro)", "lucro garantido"),
    (r"\bem\s+\d+\s+dias\s+(você\s+)?(vai\s+)?(ganhar|receber)", "promessa por prazo"),
    (r"\bresultados?\s+garantid", "resultado garantido"),
    (r"\brenda\s+extra\s+garantid", "renda extra garantida"),
)

URGENCY_PATTERNS: tuple[str, ...] = (
    r"\búltim(as)?\s+(chance|vaga)\b",
    r"\bacaba\s+(hoje|amanhã|em\s+\d+\s*h)",
    r"\bsó\s+até\b",
    r"\búltimas?\s+\d+\s+vagas\b",
)

THIRD_PARTY_MARKERS: tuple[str, ...] = (
    "depoimento",
    "aprovado por",
    "veja na tv",
    "como visto na",
    "patrocinado por",
)

FORBIDDEN_COPY_MARKERS: tuple[str, ...] = (
    "copiar",
    "copie",
    "clone",
    "clonar",
    "reproduzir",
)


@dataclass(slots=True)
class CreativeBrief:
    """Briefing estrutural de um criativo, sem material de terceiros."""

    offer_name: str
    niche: str
    price: float
    commission: float
    benefits: list[str] = field(default_factory=list)
    objections: list[str] = field(default_factory=list)
    audience: str = "público geral"
    proof_facts: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "offer_name": self.offer_name,
            "niche": self.niche,
            "price": self.price,
            "commission": self.commission,
            "benefits": list(self.benefits),
            "objections": list(self.objections),
            "audience": self.audience,
            "proof_facts": list(self.proof_facts),
        }


@dataclass(slots=True)
class CreativeDraft:
    """Rascunho original com as cinco partes da estrutura."""

    id: str
    offer_name: str
    hook: str
    problem: str
    benefit: str
    proof: str
    cta: str
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    notes: list[str] = field(default_factory=list)

    def to_text(self) -> str:
        return (
            f"GANCHO: {self.hook}\n"
            f"PROBLEMA: {self.problem}\n"
            f"BENEFÍCIO: {self.benefit}\n"
            f"PROVA: {self.proof}\n"
            f"CTA: {self.cta}\n"
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "offer_name": self.offer_name,
            "hook": self.hook,
            "problem": self.problem,
            "benefit": self.benefit,
            "proof": self.proof,
            "cta": self.cta,
            "created_at": self.created_at.isoformat(),
            "notes": list(self.notes),
            "text": self.to_text(),
        }


@dataclass(slots=True)
class ComplianceResult:
    """Resultado da revisão de compliance de um texto."""

    approved: bool
    findings: list[str] = field(default_factory=list)
    severity: str = "INFO"
    similarity: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "approved": self.approved,
            "findings": list(self.findings),
            "severity": self.severity,
            "similarity": round(self.similarity, 3),
        }


class CreativeBuilder:
    """Monta rascunhos originais a partir de dados confirmados da oferta."""

    def __init__(self, seed: int = 20261125) -> None:
        self._counter = 0
        self.seed = seed

    def build(self, brief: CreativeBrief) -> CreativeDraft:
        self._counter += 1
        benefits = brief.benefits or [
            "organizar o estudo em uma rotina curta",
            "ter um plano aplicável no dia a dia",
        ]
        objections = brief.objections or ["não tenho tempo", "já tentei antes e não funcionou"]
        proof_facts = brief.proof_facts or [
            "benefícios descritos na ficha do produto",
        ]

        hook_options = [
            f"{brief.audience.capitalize()}, o que trava {brief.niche} costuma ser método, não esforço.",
            f"Existe um caminho mais direto para {brief.niche} do que o que você tem testado.",
            f"{brief.niche} fica mais simples quando cada passo tem um objetivo claro.",
        ]
        problem_options = [
            f"Muita gente abandona porque a rotina fica difícil de sustentar: {objections[0]}.",
            f"O ponto que trava a maioria em {brief.niche} é a falta de um passo a passo claro.",
            "Quando o método não cabe na rotina real, o abandono vem antes do resultado.",
        ]
        benefit_options = [
            f"Com {brief.offer_name}, você trabalha {benefits[0]} e {benefits[1]}.",
            f"O material reúne {benefits[0]} para você ajustar à sua rotina.",
            f"A proposta é simplificar {brief.niche}: {benefits[0]}.",
        ]
        proof_options = [
            f"Provas disponíveis: {'; '.join(proof_facts)}.",
            f"Base factual do anúncio: {'; '.join(proof_facts)}.",
            f"Observação do produto: {'; '.join(proof_facts)}.",
        ]
        cta_options = [
            f"Veja como {brief.offer_name} funciona e decida se combina com você.",
            f"Conheça {brief.offer_name} e veja se faz sentido para a sua rotina.",
            f"Confira o conteúdo de {brief.offer_name} antes de decidir.",
        ]

        index = (self._counter - 1) % 3
        notes = [
            "Rascunho original gerado a partir da estrutura, sem copiar texto de terceiros.",
            f"Preço informado no briefing: R$ {brief.price:,.2f}; comissão: R$ {brief.commission:,.2f}.",
        ]
        if brief.price <= 0:
            notes.append("Preço não confirmado — remover qualquer menção a valor antes de publicar.")
        if not brief.proof_facts:
            notes.append("Sem prova factual confirmada; revisar a linha PROVA antes de publicar.")

        return CreativeDraft(
            id=f"criativo-{self._counter:04d}",
            offer_name=brief.offer_name,
            hook=hook_options[index],
            problem=problem_options[index],
            benefit=benefit_options[index],
            proof=proof_options[index],
            cta=cta_options[index],
            notes=notes,
        )

    def build_variants(self, brief: CreativeBrief, count: int = 3) -> list[CreativeDraft]:
        return [self.build(brief) for _ in range(max(1, count))]


class ComplianceChecker:
    """Checagem objetiva de texto publicitário antes de sair do PC."""

    def check(self, text: str, *, references: Sequence[str] = ()) -> ComplianceResult:
        findings: list[str] = []
        severity = "INFO"
        normalized = text.lower()

        for pattern, label in PROMISE_PATTERNS:
            if re.search(pattern, normalized):
                findings.append(f"Promessa detectada: {label}.")
                severity = "ALTA"

        urgency_hits = [p for p in URGENCY_PATTERNS if re.search(p, normalized)]
        if urgency_hits:
            findings.append(
                f"Linguagem de escassez ({len(urgency_hits)} ocorrência(s)) — revise se é verdade."
            )
            severity = "MEDIA" if severity != "ALTA" else severity

        for marker in THIRD_PARTY_MARKERS:
            if marker in normalized:
                findings.append(
                    f"Menção a terceiro (“{marker}”) — só use com autorização documentada."
                )
                severity = "ALTA" if severity != "ALTA" else severity

        for marker in FORBIDDEN_COPY_MARKERS:
            if marker in normalized:
                findings.append(
                    f"Texto sugere cópia (“{marker}”) — o Clonador deve criar material original."
                )
                severity = "ALTA"

        similarity = 0.0
        for reference in references:
            if not reference.strip():
                continue
            ratio = difflib.SequenceMatcher(
                None, " ".join(normalized.split()), " ".join(reference.lower().split())
            ).ratio()
            similarity = max(similarity, ratio)
            if ratio >= 0.75:
                findings.append(
                    f"Similaridade de {ratio * 100:.1f}% com uma referência fornecida — risco de cópia."
                )
                severity = "ALTA"

        approved = severity != "ALTA"
        return ComplianceResult(
            approved=approved,
            findings=findings,
            severity=severity,
            similarity=similarity,
        )


def brief_from_offer(offer: Any, **kwargs: Any) -> CreativeBrief:
    """Cria um briefing a partir de um registro ``Offer`` do banco local."""

    return CreativeBrief(
        offer_name=offer.name,
        niche=offer.niche,
        price=float(offer.price),
        commission=float(offer.commission),
        benefits=list(kwargs.get("benefits", [])),
        objections=list(kwargs.get("objections", [])),
        audience=str(kwargs.get("audience", "público geral")),
        proof_facts=list(kwargs.get("proof_facts", [])),
    )
