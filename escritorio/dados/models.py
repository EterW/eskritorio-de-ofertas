"""Tabelas SQLModel do Escritório de Ofertas.

Os campos monetaryos ficam em BRL e os valores de negócio ficam explícitos.
Nenhum campo de geolocalização ou conta de anúncio é enviado para fora do PC.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlmodel import Field, SQLModel


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class AgentRecord(SQLModel, table=True):
    __tablename__ = "agents"

    id: str = Field(primary_key=True, index=True)
    name: str = Field(index=True)
    role: str
    status: str = Field(default="PARADO", index=True)
    current_task: str = Field(default="Aguardando início")
    last_action: str = Field(default="Agente inicializado")
    paused: bool = Field(default=False)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class AgentLog(SQLModel, table=True):
    __tablename__ = "agent_logs"

    id: Optional[int] = Field(default=None, primary_key=True)
    agent_id: str = Field(foreign_key="agents.id", index=True)
    level: str = Field(default="INFO", index=True)
    message: str
    created_at: datetime = Field(default_factory=utc_now, index=True)


class ChatMessage(SQLModel, table=True):
    __tablename__ = "chat_messages"

    id: Optional[int] = Field(default=None, primary_key=True)
    role: str = Field(index=True)
    content: str
    created_at: datetime = Field(default_factory=utc_now, index=True)
    source: str = Field(default="LOCAL")


class TaskRecord(SQLModel, table=True):
    __tablename__ = "tasks"

    id: str = Field(primary_key=True, index=True)
    agent_id: str = Field(foreign_key="agents.id", index=True)
    prompt: str
    status: str = Field(default="PENDENTE", index=True)
    result: Optional[str] = None
    created_at: datetime = Field(default_factory=utc_now, index=True)
    finished_at: Optional[datetime] = None


class Offer(SQLModel, table=True):
    __tablename__ = "offers"

    id: str = Field(primary_key=True, index=True)
    name: str
    niche: str = Field(index=True)
    ticket_band: str = Field(default="low_ticket", index=True)
    price: float = 0.0
    commission: float = 0.0
    platform: str = ""
    affiliate_status: str = Field(default="DESCONHECIDO")
    status: str = Field(default="ENCONTRADA", index=True)
    score: int = Field(default=0, index=True)
    region: str = ""
    source_url: str = ""
    source_checked_at: Optional[datetime] = None
    found_at: datetime = Field(default_factory=utc_now, index=True)
    verified_at: Optional[datetime] = None


class TestRun(SQLModel, table=True):
    __tablename__ = "test_runs"

    id: str = Field(primary_key=True, index=True)
    offer_id: str = Field(foreign_key="offers.id", index=True)
    status: str = Field(default="PLANEJADO", index=True)
    spent: float = Field(default=0.0)
    pocket_cap: float = Field(default=150.0)
    day: int = Field(default=1)
    total_days: int = Field(default=7)
    started_at: Optional[datetime] = None
    ends_at: Optional[datetime] = None
    decision_day_2: Optional[str] = None
    decision_day_4: Optional[str] = None
    decision_day_7: Optional[str] = None


class FinancialSnapshot(SQLModel, table=True):
    __tablename__ = "financial_snapshots"

    id: Optional[int] = Field(default=None, primary_key=True)
    pocket: float = Field(default=0.0)
    receivable: float = Field(default=0.0)
    available: float = Field(default=0.0)
    month_profit: float = Field(default=0.0)
    created_at: datetime = Field(default_factory=utc_now, index=True)


class HardwareProfile(SQLModel, table=True):
    __tablename__ = "hardware_profiles"

    id: str = Field(default="pc-atual", primary_key=True)
    ram_gb: float
    vram_gb: float
    gpu_name: str = ""
    recommended_model: str
    selected_model: str
    created_at: datetime = Field(default_factory=utc_now)


class AppStateRecord(SQLModel, table=True):
    __tablename__ = "app_state"

    key: str = Field(primary_key=True)
    value: str
    updated_at: datetime = Field(default_factory=utc_now)


class CollectedAd(SQLModel, table=True):
    """Anúncio bruto coletado de uma fonte (Meta, TikTok, Hotmart, etc.)."""
    __tablename__ = "collected_ads"

    id: str = Field(primary_key=True, index=True)  # hash dedup: source|advertiser|creative_id|date
    source: str = Field(index=True)  # meta, tiktok, hotmart, monetizze, eduzz, google_trends
    advertiser: str = Field(index=True)
    niche: str = Field(default="", index=True)
    ticket_estimate: float = Field(default=0.0)
    format: str = Field(default="")  # VSL, UGC, Carousel, POV, Spark, etc.
    hook: str = Field(default="")  # primeira frase / gancho
    cta: str = Field(default="")
    scale_signal: str = Field(default="")  # ex: "12 ads ativos", "50+ vídeos mesmo áudio", "Gravity 340 ↑120"
    lp_url: str = Field(default="")
    ad_url: str = Field(default="")
    raw_payload: str = Field(default="")  # JSON string do payload original
    collected_at: datetime = Field(default_factory=utc_now, index=True)
    processed: bool = Field(default=False, index=True)


class NicheSignal(SQLModel, table=True):
    """Sinal agregado de nicho quente (derivado de múltiplos anúncios/tendências)."""
    __tablename__ = "niche_signals"

    id: str = Field(primary_key=True, index=True)  # slug do nicho normalizado
    niche: str = Field(index=True)
    category: str = Field(default="", index=True)  # saude, financas, educacao, etc.
    heat_score: float = Field(default=0.0, index=True)  # 0-100
    ad_count_7d: int = Field(default=0)
    top_sources: str = Field(default="")  # JSON list: ["meta", "tiktok", "hotmart"]
    top_advertisers: str = Field(default="")  # JSON list
    avg_ticket_estimate: float = Field(default=0.0)
    common_formats: str = Field(default="")  # JSON list
    common_hooks: str = Field(default="")  # JSON list
    common_ctas: str = Field(default="")  # JSON list
    first_seen: datetime = Field(default_factory=utc_now, index=True)
    last_updated: datetime = Field(default_factory=utc_now, index=True)
    status: str = Field(default="NOVO", index=True)  # NOVO, MONITORANDO, ESCALANDO, ESFRIANDO, MORTO


class TrendingTopic(SQLModel, table=True):
    """Tópico em alta do Google Trends / Exploding Topics."""
    __tablename__ = "trending_topics"

    id: str = Field(primary_key=True, index=True)  # hash: source|term|date
    source: str = Field(index=True)  # google_trends, exploding_topics
    term: str = Field(index=True)
    category: str = Field(default="")
    growth_pct: float = Field(default=0.0)  # ex: 500.0 = +500%
    search_volume: int = Field(default=0)
    commercial_intent: bool = Field(default=False)  # contém "curso", "como", "comprar", etc.
    related_terms: str = Field(default="")  # JSON list
    collected_at: datetime = Field(default_factory=utc_now, index=True)


class AdMetric(SQLModel, table=True):
    """Métricas de anúncios importadas do Gerenciador de Anúncios do Meta (CSV/XLSX)."""
    __tablename__ = "ad_metrics"

    id: Optional[int] = Field(default=None, primary_key=True)
    data: datetime = Field(index=True)  # data da métrica
    campanha: str = Field(default="", index=True)
    conjunto: str = Field(default="", index=True)
    anuncio: str = Field(default="", index=True)
    gasto: float = Field(default=0.0)
    impressoes: int = Field(default=0)
    cliques: int = Field(default=0)
    compras: int = Field(default=0)
    receita: float = Field(default=0.0)
    plays_3s: int = Field(default=0)
    fonte: str = Field(default="meta_ads")  # origem do arquivo
    arquivo_origem: str = Field(default="")
    row_hash: str = Field(index=True)  # hash da linha para deduplicação
    created_at: datetime = Field(default_factory=utc_now, index=True)


class Lead(SQLModel, table=True):
    """Lead do CRM mínimo."""
    __tablename__ = "leads"

    id: Optional[int] = Field(default=None, primary_key=True)
    nome: str = Field(index=True)
    contato: str = Field(default="")  # telefone, email, whatsapp
    origem: str = Field(default="")  # meta_ads, organico, indicacao, etc.
    produto: str = Field(default="")
    ticket: float = Field(default=0.0)
    etapa: str = Field(default="NOVO", index=True)  # NOVO, QUALIFICADO, CALL_MARCADA, COMPARECEU, PROPOSTA, GANHO, PERDIDO
    consentimento: bool = Field(default=False)
    consentimento_em: Optional[datetime] = None
    criado_em: datetime = Field(default_factory=utc_now, index=True)
    atualizado_em: datetime = Field(default_factory=utc_now, index=True)


class Interacao(SQLModel, table=True):
    """Interação com lead (ligação, msg, email, etc.)."""
    __tablename__ = "interacoes"

    id: Optional[int] = Field(default=None, primary_key=True)
    lead_id: int = Field(foreign_key="leads.id", index=True)
    tipo: str = Field(default="")  # CALL, WHATSAPP, EMAIL, REUNIAO, OUTRO
    texto: str = Field(default="")
    data: datetime = Field(default_factory=utc_now, index=True)


class SaldoProvedor(SQLModel, table=True):
    """Saldo de créditos por provedor de IA."""
    __tablename__ = "saldo_provedor"

    id: str = Field(primary_key=True)  # provedor_id: "groq", "cloudflare", "claude_code"
    unidade: str = Field(default="requisicoes")  # requisicoes | tokens | neurons | reais
    saldo_atual: float = Field(default=0.0)
    saldo_inicial: float = Field(default=0.0)
    fonte_saldo: str = Field(default="estimado")  # real | estimado | manual
    atualizado_em: datetime = Field(default_factory=utc_now, index=True)
    proximo_reset: Optional[datetime] = Field(default=None, index=True)
    limiar_troca_valor: float = Field(default=5.0)
    limiar_troca_tipo: str = Field(default="unidades")  # unidades | percentual


class ChamadaIA(SQLModel, table=True):
    """Registro de cada chamada de IA para auditoria e medição de consumo."""
    __tablename__ = "chamadas_ia"

    id: Optional[int] = Field(default=None, primary_key=True)
    data: datetime = Field(default_factory=utc_now, index=True)
    tarefa: str = Field(index=True)  # chat_diretor, copy_criativo, classificacao, etc.
    provedor: str = Field(index=True)  # groq, cloudflare, claude_code, ollama
    modelo: str
    latencia_ms: int
    sucesso: bool = Field(default=True, index=True)
    erro_curto: str = Field(default="")
    tokens_entrada: int = Field(default=0)
    tokens_saida: int = Field(default=0)
    consumo_unidades: float = Field(default=0.0)  # custo na unidade do provedor
    saldo_antes: float = Field(default=0.0)
    saldo_depois: float = Field(default=0.0)


class DuracaoEtapa(SQLModel, table=True):
    """Duração real de cada etapa do pipeline de ofertas (base da previsão "1ª oferta em")."""
    __tablename__ = "duracao_etapa"

    id: Optional[int] = Field(default=None, primary_key=True)
    etapa: str = Field(index=True)  # coleta, filtragem, validacao, score, analise_ia
    duracao_s: float
    sucesso: bool = Field(default=True)
    criado_em: datetime = Field(default_factory=utc_now, index=True)


class SocialMediaItem(SQLModel, table=True):
    """Roteiro, carrossel ou legenda gerado pelo agente Social Media.

    Guarda o conteúdo já validado pelo esquema (PASSO 2) e o resultado do
    linter (PASSO 3). Nada de credencial entra aqui.
    """
    __tablename__ = "social_media_items"

    id: str = Field(primary_key=True, index=True)
    formato: str = Field(index=True)  # video | carrossel | legenda
    tema: str = Field(default="", index=True)
    status: str = Field(default="rascunho", index=True)  # rascunho | aprovado | rejeitado
    eh_afiliado: bool = Field(default=False)
    palavra_cta: str = Field(default="ORBITA")
    link: str = Field(default="link da bio")
    midia_path: str = Field(default="")
    avisos: str = Field(default="")  # JSON list de achados
    conteudo: str = Field(default="")  # JSON do item validado pelo esquema
    relatorio_md: str = Field(default="")
    relatorio_json: str = Field(default="")
    criado_em: datetime = Field(default_factory=utc_now, index=True)
    atualizado_em: datetime = Field(default_factory=utc_now, index=True)
