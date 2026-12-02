# ESPECIFICAÇÃO — Agente NSI (inteligência de ofertas) no apex-zero

## OBJETIVO
Receber a URL de uma oferta e devolver a ficha completa: origem do tráfego, funil completo e métricas de funil, estimativas, stack técnico, rastreamento e UTMs, sinais de escala, pontos de atenção e risco, como replicar e veredito final. Se a oferta for boa, perguntar ao dono se quer gerar o material e já estimar quanto investir em tráfego pago para escalar, com um método pesquisado.

## REGRAS
1. Siga os padrões do projeto (prompts, cliente Ollama, SQLModel, relatórios, pipeline de ofertas). Confira nomes no código.
2. Tudo local, com Ollama. Segredos só pelo mecanismo existente; nunca em log, relatório ou prompt do LLM. Não leia .env*.
3. Fetcher: só http/https. Não acessar endereços internos (inclusive em redirecionamentos). Qualquer site público é permitido.
4. Todo número do relatório leva uma etiqueta: medido | estimado | informado_pelo_dono | indisponivel. Sem dado, escreva "indisponível". Não invente número.
5. Criativos: o agente cria material ORIGINAL (mesmo gancho, ângulo e estrutura). Referências de concorrentes ficam num swipe privado para estudo (link, data, observações). Não reaproveitar texto, imagem, vídeo ou marca de terceiros no que for publicado.
6. Pode testar com URL real. Escreva testes para as partes críticas (parser, fórmulas, bloqueio de URL interna, eventos de progresso).

## INTERAÇÃO
- O uso principal é a tela NSI Ofertas, por botões (ver docs/interface_escritorio.md). O parser do comando `NSI <url> [observações]` continua existindo internamente e aceita URL colada em qualquer texto.
- Níveis: 1 = ficha rápida (coleta, stack, funil visível). 2 = + estimativas e orçamento. 3 = + Revisor de Risco, veredito e plano de replicação. Padrão 3.
- O pipeline roda fora da thread da interface e emite eventos de progresso (etapa, status pendente/rodando/ok/erro, mensagem, resultado parcial) por uma fila. Aceita cancelamento (threading.Event) e devolve erros como dados, nunca como exceção solta.

## ENTRADA DE OFERTAS
- Manual: URL na tela NSI, lista de ofertas (inbox) na interface ou arquivo dados/ofertas_inbox.txt (uma URL por linha).
- Automática: config/fontes_ofertas.yaml, fontes ativas por padrão. Se uma fonte bloquear ou exigir login, cair para colagem manual de link e avisar na interface.
- Fontes: Biblioteca de Anúncios da Meta (a API oficial não cobre anúncios comerciais do Brasil; o acesso é pela interface web, então o dono cola as URLs ou exporta de uma extensão), Google Ads Transparency Center, TikTok Creative Center, marketplaces públicos de infoprodutos. Documente no relatório final como cada uma foi acessada.

## PIPELINE DE AGENTES
1. COLETOR: busca a página e segue links de funil visíveis (carrinho, checkout, obrigado). Extrai plataforma/stack, checkout, pixels e tags, UTMs, preço e oferta, garantia, urgência, prova social, CNPJ, contatos, políticas e avisos legais. Registrar a limitação: pixels carregados por GTM ou web pixels da plataforma podem não aparecer no HTML.
2. ANALISTA DE TRÁFEGO E ESCALA: origem do tráfego (direto, busca orgânica, busca paga, social, e-mail, referral, display) com os dados que existirem: números colados pelo dono, chave de API se ele configurar, sinais de anúncio (nº de anúncios ativos, dias no ar, versões) e UTMs observadas. Listar sinais de escala e o que cada um indica.
3. ESTIMADOR: cenários pessimista/base/otimista com premissas em config/estimativas.yaml e a conta passo a passo.
4. REVISOR DE RISCO (nível 3): agente crítico. Aponta risco de política de anúncios, risco legal a verificar (CDC, ANVISA, CONAR), fragilidades da oferta, saturação e o que invalidaria o veredito. Só avisa, não bloqueia nada.
5. ESTRATEGISTA: como replicar: ângulo, promessa, estrutura da oferta, funil, stack sugerido, plano de teste de 7 dias (usar o protocolo que o projeto já tem), métricas de decisão e critérios de parada. Cada tática leva fonte pesquisada (link) ou o rótulo "hipótese". Sem ferramenta de busca, tudo é hipótese.
6. ORÇAMENTO: seção abaixo.
7. VEREDITO: nota 0 a 100 com pesos em config (sinal de escala, margem/ticket, risco, facilidade de replicar, saturação) e classe: VALE TESTAR | TESTAR COM CAUTELA | NÃO VALE | DADOS INSUFICIENTES. Justificativa em até 5 linhas.
8. PERGUNTA: se VALE TESTAR ou TESTAR COM CAUTELA, a interface mostra o botão "Gerar material original" com diálogo de confirmação (config `perguntar_antes_de_gerar`, padrão true). Se o agente Social e o linter existirem, reaproveitar.

## ORÇAMENTO DE TRÁFEGO (premissas em config, editáveis)
- margem_por_venda = ticket × (1 − taxas − reembolso) − custo_produto − frete
- CPA_equilibrio = margem_por_venda
- ROAS_equilibrio = ticket / CPA_equilibrio
- CPA_alvo = CPA_equilibrio × (1 − lucro_desejado)
- gasto_por_criativo_ate_decidir = k × CPA_alvo (k padrão 2 a 3)
- orcamento_teste = n_criativos × gasto_por_criativo_ate_decidir, com faixa mínima e recomendada, em reais
- Valores padrão de CTR, CVR, CPM e regras de escala são premissas iniciais, não fatos. Mostrar a conta e 3 cenários. Recomendar trocar pelos dados reais após o primeiro teste.

## RELATÓRIO
Pasta do projeto: `settings.reports_dir` (por padrão `escritorio/relatorios/`). Dentro dela, subpasta `ofertas/`: `<dominio>_<data>.md` e `.json` (e HTML se o módulo já faz): 1 Resumo e veredito; 2 Origem do tráfego; 3 Funil e métricas de funil; 4 Estimativas; 5 Análise técnica (stack, rastreamento, UTMs); 6 Sinais de escala; 7 Pontos de atenção e risco; 8 Como replicar; 9 Orçamento de teste; 10 Fontes e limitações.

## PRONTO QUANDO
- A tela NSI roda a análise completa por botões e gera o relatório em `settings.reports_dir / "ofertas"`.
- Testes passam.
- Relatório final curto: arquivos criados/alterados, como rodar, fontes avaliadas e pendências.
