# ESPECIFICAÇÃO — Agente "Social Media" no apex-zero

## OBJETIVO
Adicionar ao Escritório Inteligente um agente Social Media (Fuzenix + Órbita/Eduzz). Ele gera roteiros de vídeo curto, carrosséis e legendas localmente (Ollama), valida o texto com um linter de compliance determinístico, salva rascunhos em relatorios/ e publica nas contas do próprio dono pelo módulo de publicação (Passo 5), com travas.

## REGRAS GERAIS
1. Siga o padrão dos agentes existentes (onde ficam prompts, cliente Ollama, repositório SQLModel, relatórios). Não assuma nomes: confira no código.
2. Tudo local, zero telemetria, sem novas chamadas de rede. Sem dependência nova sem avisar antes.
3. Não leia nem altere .env*. Não faça commit.
4. O agente publica nas contas do próprio dono, mas só pelo módulo do Passo 5, com as travas de lá. O LLM nunca recebe credenciais e nunca chama as APIs diretamente. Mensagens para Telegram/Discord só saem pela fila existente, com flush() explícito.
5. Python do projeto: .venv\Scripts\python -m pytest
6. Passos pequenos; rode os testes a cada passo.

## MÉTODO
- TDD no linter, nos esquemas e na publicação: teste que falha, depois código, depois refatore.
- Depuração sistemática só quando um teste falhar sem causa óbvia: reproduzir, isolar, corrigir, proteger com teste.
- Auditoria ao final, só nos pontos novos (linter, config, fila de mensagens, caminhos de arquivo e, principalmente, publicação: segredos, logs, idempotência e travas).
- Se o ambiente tiver skills com esses nomes, use-as.

## PASSO 1 — Base de conhecimento versionada
Crie um YAML (na pasta de config do projeto, ex.: config/conhecimento/fuzenix_orbita.yaml). Cada fato tem status: confirmado, informado (dito pelo responsável, falta fonte oficial) ou confirmar.

orbita_eduzz:
  - fato: "Eduzz é plataforma de vendas e pagamentos para produtores e afiliados"
    status: confirmado
  - fato: "Órbita é o painel da Eduzz: produtos, vendas, links, afiliados, coprodutores e financeiro"
    status: confirmado
  - fato: "Coprodução permite dividir o lucro com pagamentos automatizados"
    status: confirmado
fuzenix:
  - fato: "Plataforma all-in-one para infoprodutores, coprodutores e gestores de tráfego"
    status: informado
  - fato: "Player de vídeo próprio com VSL interativa"
    status: informado
  - fato: "Construtor de páginas e funis com IA"
    status: informado
  - fato: "Rastreamento com Pixel e API de Conversões"
    status: informado
  - fato: "Inteligência de ofertas escaladas"
    status: informado
  - fato: "Recuperação de carrinho abandonado no WhatsApp"
    status: informado
integracao:
  - fato: "Integração Fuzenix ↔ Eduzz (Órbita)"
    status: confirmar   # NÃO afirmar "nativa" até virar confirmado

Regra: o agente só afirma fatos confirmado/informado. Menção a algo confirmar ou fora da base vira aviso e exige revisão humana.

## PASSO 2 — Esquemas de saída (pydantic/SQLModel, conforme o projeto)
- VideoCurto: ganchos (exatamente 3), blocos (tempo, fala, visual), cta, hashtags (3 a 5), duracao_s (30 a 60).
- Carrossel: 5 a 8 slides; titulo até 40 caracteres; corpo até 3 linhas; último slide é CTA.
- Legenda: headline, corpo (parágrafos de 1 a 2 frases), hashtags (3 a 5).
- Campos comuns: tema, palavra_cta (padrão ORBITA), link (padrão "link da bio"), eh_afiliado: bool, status (rascunho | aprovado | rejeitado), avisos (lista), midia_path (opcional).
- Se eh_afiliado for verdadeiro, deve haver divulgação ("link de afiliado" ou #publi).

## PASSO 3 — Linter de compliance (determinístico, sem LLM, sem rede)
Recebe o texto e devolve achados com nivel (bloqueia | aviso), regra e trecho.
BLOQUEIA:
- Promessa de ganho, resultado ou prazo: "prometo", "garantido", "fique rico", "sem risco", "resultado em X dias".
- Absolutos: "zero", "nunca", "100%", "sem perda", "sem erro", "sempre", "impossível falhar". Use fronteira de palavra e trate acentos e maiúsculas.
- Hashtags fora de 3 a 5.
- Slide com título > 40 caracteres ou corpo > 3 linhas.
- Falta de divulgação quando eh_afiliado é verdadeiro.
AVISO (exige revisão humana):
- Termos/recursos fora da base ou com status confirmar: "event_id", "dedup", "nativo/nativa", "enriquece o pixel", "checkout transparente", "recuperação 24/7", "uma assinatura a menos", "elimina X ferramentas".
- Afirmar que a integração Fuzenix ↔ Eduzz funciona enquanto o status for confirmar.
- Visual que sugere resultado, como "gráfico de CPA caindo".
- Causalidade de resultado ("CPA cai porque...") sem linguagem de possibilidade ("tende a", "pode").
O resultado do linter é a única validação que vale; nunca confie no checklist que o LLM escreve sobre si mesmo.

## PASSO 4 — Agente e fluxo
1. Entrada: tema (opcional), formato (video, carrossel, legenda), eh_afiliado, palavra_cta, link.
2. Sem tema: gerar 3 ganchos/temas e desenvolver o melhor. Tema padrão: "Como conectar VSL e rastreamento da Fuzenix com a Eduzz (Órbita) para parar de perder vendas".
3. Prompt do agente (arquivo versionado onde ficam os prompts dos outros agentes) com papel, tom (português do Brasil, direto, gancho nos 3 primeiros segundos), formatos, regras e a base do Passo 1 injetada. Papéis fixos: Fuzenix = conversão, funil, VSL, rastreamento; Órbita (Eduzz) = vendas, pagamentos, afiliados.
4. Gerar via cliente Ollama existente. Validar com esquema e linter. Se houver bloqueia, regenerar até 2 vezes passando os achados como correção; se persistir, salvar como rascunho com os avisos.
5. Salvar no SQLite (repositório existente) e exportar em `settings.reports_dir / "social_media"` (MD e JSON; HTML se o módulo já faz).
6. Se avisos não estiver vazio, o relatório mostra no topo "Revisar antes de publicar" com a lista.
7. Aprovação humana muda o status para aprovado. No modo automático (Passo 5), rascunho sem nenhum achado também pode ser aprovado pelo sistema. Só itens aprovado entram na fila de publicação e no mensageiro.
8. Registrar o agente no escritório (nome sugerido "Social") com o mesmo mecanismo dos outros. Se a interface exigir mudança grande, entregue o backend e deixe a UI como pendência.

## PASSO 5 — Publicação pelo próprio agente
Conectores (um arquivo por rede; interface: validar_conta(), publicar(item) -> resultado, agendar(item, quando)):
- Somente APIs oficiais, em contas do próprio dono. Nada de automação de navegador, scraping ou contas falsas.
- Comece por UM conector (o escolhido no config); os demais ficam como stubs. Antes de implementar cada um, leia a documentação oficial e registre os requisitos (tipo de conta, aprovação de app, limites, se o post sai público ou privado até auditoria). Não assuma.
- Roteiro é texto: para vídeo, carrossel ou imagem o item precisa de midia_path existente. Sem mídia, só publica legenda/texto nas redes que aceitam.
Modos por conta (config/publicacao.yaml, padrão manual):
- manual: publica só quando o dono confirmar.
- agendado: publica no horário, mas só itens aprovados por humano.
- automatico: publica sozinho só se o item tiver zero bloqueia e zero aviso. Só liga com auto_confirmado: true na conta.
Travas obrigatórias (em código, testadas):
1. Linter sem bloqueia antes de qualquer publicação, em qualquer modo.
2. dry_run: true por padrão (monta e valida, não envia).
3. Limites por conta: posts por dia, intervalo mínimo e janela de horário.
4. Kill switch: arquivo dados/PARAR_PUBLICACAO ou flag no config interrompe tudo.
5. Idempotência: id_publicacao único; nunca publica duas vezes, nem após falha. Falha de rede: status falhou, no máximo 2 retentativas com backoff.
6. Divulgação de afiliado conferida de novo ao publicar.
7. Log local (tabela SQLite ou dados/publicacoes.log): quando, conta, item, resultado, id do post. Sem tokens.
8. Credenciais só pelo mecanismo de segredos do projeto (.env.age). Nunca no prompt do LLM, em log ou em relatório.
9. Fora de escopo: comentar, responder DM ou curtir em massa automaticamente.
Interface mínima: listar fila, aprovar, publicar agora, pausar tudo (kill switch), ver log.

## PASSO 6 — Testes (pytest, escritorio/testes/)
O linter DEVE sinalizar:
- "Carrinho abandonado? Zero recuperação automática." -> bloqueia (absoluto)
- "Zero WhatsApp automático." -> bloqueia (absoluto)
- "Não prometo resultado. Prometo dado que chega." -> bloqueia (promessa)
- "Rastreamento sem perda de dados" -> bloqueia (absoluto)
- 7 hashtags (#infoprodutor #gestordetrafego #vsl #pixel #caapi #eduzz #fuzenix) -> bloqueia (limite 3 a 5)
- "event_id dedupado" -> aviso
- "Dados de cliente enriquecem o pixel" -> aviso
- "Recuperação 24/7" -> aviso
- "Uma assinatura a menos no stack" -> aviso
- "[gráfico de CPA caindo]" -> aviso
- "Quando os dois se falam, o evento Purchase sai no tempo certo" -> aviso (integração confirmar)
DEVE passar sem achado:
- "CPA tende a cair"
- "A Fuzenix cuida da conversão; a Órbita (Eduzz) cuida da venda"
Também teste: esquemas (limites), divulgação de afiliado, rascunho -> aprovado, envio bloqueado se não aprovado, módulo funcionando sem rede.
Publicação (conector falso/mock, nunca rede real):
- Item com bloqueia nunca publica, em nenhum modo.
- automatico com qualquer aviso não publica; sem avisos, publica.
- automatico sem auto_confirmado: true se comporta como manual.
- dry_run não chama o conector de envio.
- Limite diário, intervalo mínimo e janela de horário respeitados.
- Kill switch interrompe a fila na hora.
- Mesmo id_publicacao não publica duas vezes, inclusive após falha e retentativa.
- Afiliado sem divulgação não publica.
- Token/segredo nunca aparece em log, relatório nem no prompt do LLM.
- Mídia exigida e midia_path ausente -> falha com status claro.

## DEFINIÇÃO DE PRONTO
- Testes novos e antigos passam.
- Um comando de exemplo gera um roteiro de vídeo e salva em `settings.reports_dir / "social_media"`.
- Nenhuma publicação real durante o desenvolvimento (só dry-run e mocks) e nada commitado. A primeira publicação real é feita pelo dono, em modo manual.
- Relatório final curto: arquivos criados/alterados, como rodar, requisitos das APIs conferidos na documentação oficial, pendências (inclusive o status confirmar da integração) e resultado da auditoria.
