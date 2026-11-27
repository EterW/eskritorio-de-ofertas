"""Catálogo de contratação do RH.

Inspirado no repositório **agency-agents** (https://github.com/msitarzewski/agency-agents),
de Mike Sitarzewski, licença MIT. Cada vaga abaixo corresponde a um agente de lá
(campo ``origem``); nome, cargo, resumo e tarefas foram adaptados em português
para um escritório que garimpa e valida ofertas. Não copiamos os textos originais.

``area`` diz em que tipo de demanda a pessoa ajuda; ``perfil`` define como ela
reage sob pressão e com quem costuma discutir.
"""

from __future__ import annotations

from dataclasses import dataclass

REPO_ORIGEM = "https://github.com/msitarzewski/agency-agents"

AREAS = ("ofertas", "criativos", "midia", "dados", "equipe")

# Perfis de personalidade: quanto o estresse sobe e quem bate de frente com quem.
PERFIS = {
    "acelerado": {"estresse": 1.25, "conflita": {"detalhista", "cetico"}},
    "detalhista": {"estresse": 1.10, "conflita": {"acelerado", "criativo"}},
    "cetico": {"estresse": 1.00, "conflita": {"acelerado", "criativo"}},
    "criativo": {"estresse": 0.95, "conflita": {"detalhista", "cetico"}},
    "calmo": {"estresse": 0.70, "conflita": set()},
}


@dataclass(frozen=True, slots=True)
class Vaga:
    id: str
    nome: str          # curto: aparece no rótulo do boneco
    cargo: str         # curto: segunda linha do rótulo
    area: str
    perfil: str
    resumo: str
    tarefas: tuple[str, ...]
    origem: str        # caminho no agency-agents

    @property
    def url(self) -> str:
        return f"{REPO_ORIGEM}/blob/main/{self.origem}.md"


CATALOGO: tuple[Vaga, ...] = (
    # ---------------------------------------------------------------- ofertas
    Vaga("trend_researcher", "Radar", "Tendências de mercado", "ofertas", "cetico",
         "Acha tendências antes de todo mundo e mede se a oportunidade é real.",
         ("Cruzando sinais de tendência", "Comparando concorrentes do nicho", "Medindo tamanho da oportunidade"),
         "product/product-trend-researcher"),
    Vaga("offer_strategist", "Oferta", "Oferta e isca", "ofertas", "acelerado",
         "Monta ofertas irresistíveis e iscas que atraem comprador qualificado.",
         ("Desenhando a equação de valor", "Testando bônus e garantia", "Escrevendo a isca digital"),
         "sales/sales-offer-lead-gen-strategist"),
    Vaga("pricing_analyst", "Preço", "Preço e margem", "ofertas", "detalhista",
         "Define preço olhando custo, concorrente e margem que sobra no fim.",
         ("Calculando margem depois das taxas", "Comparando preço da concorrência", "Simulando faixas de preço"),
         "specialized/specialized-pricing-analyst"),
    Vaga("cross_border", "Global", "E-commerce e TikTok Shop", "ofertas", "acelerado",
         "Conhece marketplaces, TikTok Shop, frete internacional e fornecedor.",
         ("Checando prazo de frete", "Comparando fornecedores", "Lendo vitrine do TikTok Shop"),
         "marketing/marketing-cross-border-ecommerce"),
    Vaga("reality_checker", "Realidade", "Prova antes de aprovar", "ofertas", "cetico",
         "Não aprova nada sem evidência. A resposta padrão é \"precisa de mais prova\".",
         ("Pedindo prova da promessa", "Derrubando aprovação sem dado", "Revisando evidências"),
         "testing/testing-reality-checker"),
    Vaga("evidence_collector", "Evidência", "Coleta de provas", "ofertas", "detalhista",
         "Junta prints e evidências e marca com honestidade o que não foi testado.",
         ("Tirando prints da página", "Registrando o que não foi testado", "Organizando evidências"),
         "testing/testing-evidence-collector"),
    # ---------------------------------------------------------------- criativos
    Vaga("creative_strategist", "Criativo", "Copy de anúncio", "criativos", "criativo",
         "Escreve anúncios e monta testes de criativo para Google e Meta.",
         ("Escrevendo variações de headline", "Montando teste A/B de criativo", "Revisando chamada para ação"),
         "paid-media/paid-media-creative-strategist"),
    Vaga("tiktok_strategist", "TikTok", "Conteúdo para TikTok", "criativos", "acelerado",
         "Entende a cultura do TikTok e cria vídeos com chance de viralizar.",
         ("Roteirizando vídeo curto", "Estudando sons em alta", "Planejando ganchos de 3 segundos"),
         "marketing/marketing-tiktok-strategist"),
    Vaga("content_creator", "Conteúdo", "Calendário e copy", "criativos", "criativo",
         "Planeja calendário editorial e escreve textos para várias redes.",
         ("Montando calendário da semana", "Escrevendo legenda", "Adaptando texto por rede"),
         "marketing/marketing-content-creator"),
    Vaga("instagram_curator", "Insta", "Instagram e visual", "criativos", "criativo",
         "Cuida da estética do Instagram e de carrosséis, Reels e Stories.",
         ("Desenhando carrossel", "Escolhendo capa do Reels", "Planejando Stories"),
         "marketing/marketing-instagram-curator"),
    Vaga("visual_storyteller", "Visual", "Narrativa visual", "criativos", "calmo",
         "Transforma ideia em história visual fácil de entender.",
         ("Montando storyboard", "Escolhendo paleta do anúncio", "Simplificando a mensagem"),
         "design/design-visual-storyteller"),
    Vaga("image_prompt", "Imagem", "Prompts de imagem", "criativos", "detalhista",
         "Escreve descrições precisas para gerar imagens de anúncio com IA.",
         ("Escrevendo prompt de mockup", "Ajustando luz e enquadramento", "Revisando imagem gerada"),
         "design/design-image-prompt-engineer"),
    # ---------------------------------------------------------------- mídia
    Vaga("paid_social", "Social Ads", "Meta e TikTok Ads", "midia", "acelerado",
         "Monta campanhas pagas em Meta, TikTok e outras redes, do topo ao fundo do funil.",
         ("Separando públicos", "Montando estrutura de campanha", "Ajustando orçamento por conjunto"),
         "paid-media/paid-media-paid-social-strategist"),
    Vaga("ppc_strategist", "Busca", "Google Ads", "midia", "detalhista",
         "Arquiteta campanhas de busca e shopping com foco em resultado.",
         ("Escolhendo palavras-chave", "Negativando termos ruins", "Revisando lances"),
         "paid-media/paid-media-ppc-strategist"),
    Vaga("media_auditor", "Auditor", "Auditoria de contas", "midia", "cetico",
         "Passa a conta de anúncios num pente-fino e acha dinheiro desperdiçado.",
         ("Auditando estrutura da conta", "Caçando gasto desperdiçado", "Checando rastreamento"),
         "paid-media/paid-media-auditor"),
    Vaga("tracking", "Pixel", "Rastreamento e pixel", "midia", "detalhista",
         "Garante que pixel, eventos e atribuição contam a venda certa.",
         ("Testando evento de compra", "Conferindo pixel", "Revisando atribuição"),
         "paid-media/paid-media-tracking-specialist"),
    # ---------------------------------------------------------------- dados
    Vaga("growth_hacker", "Growth", "Experimentos rápidos", "dados", "acelerado",
         "Roda experimentos rápidos para achar o canal que escala barato.",
         ("Desenhando experimento", "Medindo conversão do funil", "Cortando o que não funciona"),
         "marketing/marketing-growth-hacker"),
    Vaga("pipeline_analyst", "Pipeline", "Saúde do funil", "dados", "detalhista",
         "Lê o funil de vendas e mostra onde o dinheiro está travando.",
         ("Medindo velocidade do funil", "Revisando previsão", "Achando gargalo"),
         "sales/sales-pipeline-analyst"),
    Vaga("feedback", "Feedback", "Voz do cliente", "dados", "calmo",
         "Junta comentários e reclamações e transforma em decisão.",
         ("Lendo comentários dos anúncios", "Agrupando objeções", "Resumindo o que o cliente pede"),
         "product/product-feedback-synthesizer"),
    Vaga("email_strategist", "E-mail", "E-mail e automação", "dados", "calmo",
         "Monta sequências de e-mail de boas-vindas, nutrição e recuperação.",
         ("Escrevendo sequência de boas-vindas", "Segmentando a lista", "Checando entregabilidade"),
         "marketing/marketing-email-strategist"),
    # ---------------------------------------------------------------- equipe
    Vaga("org_psych", "Clima", "Clima da equipe", "equipe", "calmo",
         "Observa estresse e conflitos e ajuda a equipe a não se esgotar.",
         ("Conversando com quem está sobrecarregado", "Mediando conflito", "Medindo clima da equipe"),
         "specialized/organizational-psychologist"),
)

POR_ID: dict[str, Vaga] = {v.id: v for v in CATALOGO}

# Perfil e área dos funcionários originais (não vieram do catálogo).
PERFIL_ORIGINAL: dict[str, tuple[str, str]] = {
    "diretor": ("calmo", "equipe"), "minerador": ("acelerado", "ofertas"), "tendencias": ("cetico", "ofertas"),
    "funil": ("detalhista", "ofertas"), "numeros": ("detalhista", "dados"), "verificador": ("cetico", "ofertas"),
    "clonador": ("criativo", "criativos"), "professor": ("calmo", "midia"), "tesoureiro": ("detalhista", "dados"),
    "compliance": ("cetico", "criativos"), "mensageiro": ("calmo", "equipe"), "arquivista": ("calmo", "dados"),
    "analista_metricas": ("detalhista", "dados"),
}


def buscar_vaga(texto: str) -> Vaga | None:
    """Acha uma vaga pelo id, nome, cargo ou área (para /contratar <algo>)."""
    alvo = texto.strip().lower()
    if not alvo:
        return None
    for v in CATALOGO:
        if alvo in (v.id, v.nome.lower()):
            return v
    for v in CATALOGO:
        if alvo in v.cargo.lower() or alvo in v.resumo.lower():
            return v
    for v in CATALOGO:
        if alvo == v.area:
            return v
    return None
