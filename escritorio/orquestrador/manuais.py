"""Manuais de boas práticas que cada etapa de um squad segue.

Inspirados nos guias de ``_opensquad/core/best-practices`` do repositório
**opensquad** (https://github.com/renatoasse/opensquad), de Renato Asse, licença MIT,
e nas skills ad-angle-miner e plan-campaign do **goose-skills**
(https://github.com/gooseworks-ai/goose-skills, GooseWorks, licença MIT).
Resumidos e adaptados em português para um escritório de ofertas; não são cópia
do texto original.
"""

from __future__ import annotations

ORIGEM = "https://github.com/renatoasse/opensquad/tree/master/_opensquad/core/best-practices"

REGRAS_GERAIS = (
    "Escreva em português do Brasil, natural, como alguém vendendo no Brasil. "
    "Use SOMENTE os dados fornecidos. Se um dado não existe, escreva 'não confirmado'. "
    "Nunca invente preço, comissão, porcentagem, depoimento ou resultado. "
    "Não escreva NENHUM número que não esteja nos DADOS (nem anos, dias, quantidades ou valores): "
    "linhas com números inventados são apagadas automaticamente. "
    "Se a oferta for SIMULADA, diga isso. Seja direto: listas curtas, sem enrolação."
)

MANUAIS: dict[str, str] = {
    "pesquisa": (
        "Pesquisa: comece pela pergunta certa (quem compra, por quê, o que trava a compra). "
        "Separe FATO (veio dos dados) de HIPÓTESE (sua leitura) e marque cada uma. "
        "Liste a dor principal, 3 objeções e as promessas que os dados sustentam. "
        "Diga o que falta saber para decidir."
    ),
    "estrategia": (
        "Estratégia: proponha poucas opções realmente diferentes (dor, curiosidade, demonstração). "
        "Para cada uma: para quem é, qual gancho, o FATO dos dados que sustenta a promessa e as palavras "
        "que o cliente usaria; ângulo sem fato que o sustente não entra. "
        "Termine recomendando UMA e explicando a escolha em uma frase."
    ),
    "campanha": (
        "Campanha: parta da conta (orçamento, custo por venda, lucro por venda) e nunca credite a campanha "
        "pelo que já venderia sem ela. Cada canal recebe RODAR, TESTAR, DEPOIS ou NÃO com motivo. "
        "Testes pequenos primeiro, com o que medir e a data de decidir; sem número que não esteja na conta."
    ),
    "copywriting": (
        "Copy: o gancho decide tudo; escreva o gancho primeiro e só depois o corpo. "
        "Uma ideia por frase, frases curtas. Fale da transformação, não da característica. "
        "Toda peça termina com uma chamada para ação específica. "
        "Use as palavras do público. Nada de promessa impossível, claim médico ou financeiro sem prova, "
        "nem dizer que é 'original' sem confirmação."
    ),
    "revisao": (
        "Revisão: leia como o cliente cético e como o revisor da plataforma. "
        "Aponte cada promessa sem prova, número sem fonte, claim de saúde/dinheiro e risco de bloqueio. "
        "Dê o veredito (APROVADO ou PRECISA AJUSTE), a lista do que mudar e a versão final corrigida."
    ),
    "reels_shorts": (
        "Vídeo curto (Reels/TikTok/Shorts): gancho nos 3 primeiros segundos, uma ideia por vídeo, "
        "roteiro em cenas curtas (o que aparece e o que se fala), legenda na tela e CTA no fim. "
        "Entregue 3 roteiros com ganchos diferentes."
    ),
    "whatsapp": (
        "WhatsApp e e-mail: mensagens curtas, pessoais e com um único objetivo cada. "
        "Sequência com começo (aquecimento), meio (prova e objeções) e fim (chamada clara). "
        "Sem caixa alta gritando e sem urgência falsa."
    ),
    "dados": (
        "Números: mostre só contas que dá para fazer com os dados recebidos e diga a fórmula. "
        "Inclua custos (taxas, frete, anúncio de teste) quando existirem; se faltarem, diga quais faltam. "
        "Termine com a decisão: vale testar, testar pequeno ou descartar."
    ),
}


def manual(nome: str) -> str:
    return MANUAIS.get(nome, "")
