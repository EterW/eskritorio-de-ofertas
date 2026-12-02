# PROMPT DE CONTINUAÇÃO — apex-zero (interface completa, agentes, oferta manual e Radar do Reclame Aqui)

Você é o engenheiro sênior responsável pelo apex-zero. Continue exatamente de onde a sessão anterior parou e vá até o fim, etapa por etapa, sem pedir confirmação entre elas. Trabalhe com cuidado: o objetivo é uma aplicação que abre, é bonita, responde a todo clique e não mostra erro para o dono.

## 0. Antes de escrever qualquer código

1. Leia, nesta ordem: `CLAUDE.md`, `AGENTS.md`, `docs/progresso.md` (a fonte da verdade sobre onde parou), `docs/arquitetura_ui.md`, `docs/interface_escritorio.md`, `docs/diagnostico_ui.md`, `docs/agente_nsi_ofertas.md` e `docs/agente_social_media.md`.
2. Rode a suíte e confirme o ponto de partida: `.venv\Scripts\python -m pytest -q` (ao pausar: **925 passed, 3 skipped**). Se não estiver verde, conserte antes de seguir.
3. No PowerShell, defina `$env:PYTHONIOENCODING="utf-8"` antes de rodar Python que imprime acentos.

## 1. Regras de trabalho (valem para tudo)

- Raiz `D:\apex-zero`, Windows. Python `.venv\Scripts\python`. Lint: `.venv\Scripts\python -m ruff check <arquivos tocados>`.
- Versões instaladas: pygame-ce 2.5.8, pygame_gui 0.6.14, SQLModel 0.0.50, pydantic 2.14.4, httpx 0.28.1, ruff 0.14.6; Ollama local com `qwen3:4b-instruct`. Confira a API real no pacote instalado antes de usar; não assuma de memória.
- Convenções: `from __future__ import annotations`; pydantic `ConfigDict(extra="ignore")`; dataclasses com `slots=True`; `logging.getLogger(__name__)`; type hints em tudo; sem TODO, placeholder, código morto ou número mágico (use `ui/tokens.py`).
- Camadas: domínio (regras, NSI, Radar), serviços (`escritorio/servicos/`), UI (`escritorio/ui/`), app. **A UI nunca chama rede nem LLM direto**: tudo passa por serviço e pelo executor em thread (`ui/trabalhos.py`) com fila de eventos.
- TDD nas regras (fórmulas, validação, distribuição, layout, privacidade): teste que falha primeiro, depois o código.
- Nunca leia nem altere `.env*`. Segredos nunca em log, relatório ou prompt do LLM. **Não faça commit.** Sem dependência nova sem explicar antes por quê.
- Nenhuma publicação real em rede social (só dry-run e conectores falsos).
- Ao fim de cada etapa: suíte inteira verde, ruff limpo nos arquivos tocados, `docs/progresso.md` atualizado (feito, arquivos, testes, próximo passo) e um resumo de até 8 linhas. Se o contexto for compactado, retome lendo `docs/progresso.md`.

## 2. Estado atual (resumo de `docs/progresso.md`)

- ETAPA 0 concluída. Núcleo NSI já existe (parser, fetcher seguro, coletor, tráfego, estimador, orçamento, revisor de risco, red team, estrategista, veredito, material, relatório, pipeline com eventos e cancelamento).
- ETAPA 1 pela metade: `docs/arquitetura_ui.md`, `ui/tokens.py`, tema unificado em `ui/tema.py` (`theme.py` removido), `ui/layout.py`, `ui/trabalhos.py`, `ui/erros.py`, `ui/prefs.py`, `ui/estado.py`, 14 componentes em `ui/componentes/`, serviços `servicos/nsi.py`, `relatorios.py`, `agentes.py`, telas `ui/telas/` `escritorio.py`, `ofertas.py`, `relatorios.py`, `agentes.py`.
- **Ainda não dá para abrir a interface nova**: falta a janela principal que junta tudo. O app ainda abre a interface antiga.
- Agentes no código: **14** (13 originais + Social). **O Radar será o 15º.**
- Pendências técnicas já anotadas: thread `vigiar` em `orchestrator._handle_nsi` nunca termina; o fetcher recusa `Location` relativo; IPv4 mapeado em IPv6 (`::ffff:127.0.0.1`) a conferir; DNS que muda entre checagem e conexão.

## 3. ETAPA 1 — Terminar a fundação e abrir a interface nova

Na ordem de `docs/progresso.md`:

1. `servicos/configuracoes.py` + `ui/telas/configuracoes.py`. Editar `config/*.yaml` linha a linha **preservando comentários** (teste antes). Campos: modo Natal (auto/ligado/desligado), perguntar antes de gerar, fontes de ofertas ativas, premissas de estimativa com validação numérica inline, agentes com gorro, agendamento do Radar. Botões **Salvar** e **Restaurar padrão** (com confirmação).
2. `ui/aplicacao.py` — a janela principal:
   - Barra superior: nome do app, tela atual, indicador de atividade dos agentes, botão Modo Natal, relógio.
   - Menu lateral: Escritório, Análise de Ofertas, Radar, Relatórios, Agentes, Configurações (ícone + texto, item ativo destacado).
   - Área central com a tela atual; painel direito contextual; barra inferior (status, última ação, atalhos); chat com o Diretor recolhível.
   - Container `Servicos`, despacho de ações `"tela:acao"` sempre via `CentralErros.protegido`, foco de campos, toasts, diálogo, tooltip, consumo do executor, preferências e encerramento limpo (todas as threads terminam ao fechar).
3. `escritorio/app.py` passa a abrir a interface nova; a antiga continua disponível com `--classico`.
4. Testes sem janela (`SDL_VIDEODRIVER=dummy`, `SDL_AUDIODRIVER=dummy`): criar o app, trocar todas as telas, layout sem sobreposição nem corte em **1280x720, 1600x900 e 1920x1080**. Capturas em `relatorios/ui_screenshots/` com `escritorio/testes/captura_telas.py` (caminho real: superfície base → escala → blit → `manager.update` → `manager.draw_ui`).
5. **Olhe cada captura** e corrija o que estiver feio, desalinhado, apertado ou cortado. Janela pequena deve reorganizar o layout, não só encolher.

## 4. ETAPA 2 — Telas completas e tudo interativo

Cada ação do sistema é um botão, menu, campo, diálogo ou atalho. Nada depende de digitar comando no chat.

### 4.1 Análise de Ofertas — link manual (prioridade máxima)

O dono encontra uma oferta e cola o link. Os agentes fazem o trabalho sozinhos, **sem erro na tela**.

- Campo grande "Cole aqui o link da oferta" com botão **Colar** (Ctrl+V também cola), validação inline ao digitar (vazio, sem http/https, endereço interno, texto que não é link) com mensagem ao lado do campo, nunca em popup. Aceita link colado no meio de um texto.
- Observações opcionais do dono (ex.: "vi 40 anúncios ativos") viram dado **informado pelo dono**.
- Nível 1 | 2 | 3 (padrão 3). **Analisar oferta** (fica desabilitado enquanto roda) e **Cancelar** (interrompe de verdade e restaura a tela).
- Stepper com as etapas Coletor → Tráfego e escala → Estimador → Revisor de Risco → Estrategista → Orçamento → Veredito, cada uma pendente/rodando/ok/erro. **O agente da etapa atual anda até a mesa, acende o monitor e ganha halo no escritório.**
- Resultado em cartões: Veredito (badge VALE TESTAR verde, TESTAR COM CAUTELA âmbar, NÃO VALE vermelho, DADOS INSUFICIENTES cinza, com nota), Tráfego, Funil, Estimativas, Stack e rastreamento, Sinais de escala, Riscos, Como replicar, Orçamento de teste. **Todo número mostra a etiqueta**: medido, estimado, informado pelo dono ou indisponível.
- Ações: Abrir relatório completo, Copiar resumo, Salvar na lista, **Gerar material original** (só com diálogo de confirmação, criativo sempre original), Nova análise.
- Lista de ofertas: adicionar link, remover, Analisar selecionada, Analisar todas (em fila, status por item). Também lê `dados/ofertas_inbox.txt`.
- **Robustez — cada caso tem teste e vira mensagem clara, nunca travamento nem exceção**: sem internet; DNS não resolve; timeout; site lento; 403/429/captcha; redirecionamento para endereço interno (recusado); página sem preço ou sem dados (campos ficam "indisponível" com o motivo); Ollama desligado (as etapas sem IA continuam e o relatório diz o que faltou); cancelar no meio; clique duplo; mesmo link duas vezes; exceção inesperada em qualquer etapa (vira aviso com "Ver detalhes" e log em `dados/app.log`, o app continua aberto).

### 4.2 Demais telas

- **Escritório**: clicar no agente seleciona e abre o painel com nome, função, estado e botões Ver trabalho atual, Pausar/Retomar e Abrir último relatório; menu de contexto com clique direito; botões flutuantes Nova análise e Abrir relatórios; zoom com a roda do mouse e arrastar para mover.
- **Relatórios**: lista com busca e filtro por veredito/tipo, visualizador rolável do `.md`, Abrir pasta, Exportar JSON, Excluir com confirmação.
- **Agentes**: grade de todos os agentes com estado, tarefa atual e Pausar/Retomar.
- **Configurações**: conforme a ETAPA 1.
- Atalhos: Ctrl+N nova análise, Ctrl+V cola link, Esc fecha diálogo, Enter confirma, F11 tela cheia, 1 a 6 trocam de tela. Tooltip em todo botão de ícone.
- Estados vazio, carregando, erro e sucesso desenhados em todas as telas.

### 4.3 Aparência dos agentes (melhorar de verdade)

- Sprites originais mais caprichados no gerador existente (`ui/sprites/gerador.py`, subir `VERSAO`): cabeça e rosto mais legíveis, roupa com sombra e destaque, acessório que identifica a função (fone no Mensageiro, prancheta no Verificador, calculadora no Tesoureiro, gráfico no Analista, lupa no Radar etc.), contorno limpo.
- Animações: respirar parado, digitar, falar, andar nas 4 direções e uma pausa variada (alongar, tomar café, olhar o celular), sem todos ao mesmo tempo.
- Estados bem visíveis: halo e monitor aceso para quem trabalha na análise atual, ícone de pausado, de erro e de "esperando você"; sombra no chão; hover destaca e mostra tooltip com nome, função e tarefa.
- Rótulos legíveis que nunca se sobrepõem nem cobrem o painel; balões de fala que não saem da tela.
- Teste: âncoras e quadros corretos em todas as direções; capturas de perto para conferir.

Testes da etapa: cliques simulados nos botões principais, botão desabilitado durante a ação, cancelar restaura, validação inline, exceção dentro de uma ação vira aviso e log sem fechar o app. Capturas de cada tela e correção visual.

## 5. ETAPA 3 — Completar a análise de ofertas (NSI)

Implemente só o que falta (ver levantamento em `docs/progresso.md`):

- Mapa etapa → agente do escritório e destaque ligado à tela.
- Fetcher: resolver `Location` relativo contra a URL atual e checar o host de novo; recusar IPv4 mapeado em IPv6, IPv6 interno e DNS que aponta para rede local; checar o IP no momento da conexão.
- Ligar a tela Análise de Ofertas ao pipeline pela fila de eventos (sem chamar rede na UI).
- Corrigir a thread `vigiar` que nunca termina.
- Garantir etiqueta em todo número do relatório (`settings.reports_dir / "ofertas"`: `<dominio>_<data>.md` e `.json`).
- Teste de ponta a ponta com **uma URL pública real** e relatório mostrando quais campos ficaram indisponíveis e por quê.

## 6. ETAPA 4 — Radar de Reclamações (Reclame Aqui) — agente 15

Crie `docs/radar_reclamacoes.md` com esta especificação, acrescente o bloco do final desta seção ao `AGENTS.md` e implemente.

**Objetivo.** Todo dia, ler as reclamações recentes das principais plataformas de venda online no Reclame Aqui, descobrir quais produtos estão sendo mais citados e distribuir o resultado para os outros agentes. Premissa: volume e crescimento de reclamações indicam volume de vendas; o tipo de reclamação diz se é oportunidade ou alerta.

**Acesso à internet.**
- O Radar navega sozinho em `reclameaqui.com.br`: coleta automática ligada por padrão, no agendamento diário e no botão **Atualizar agora**.
- Coletor dedicado com httpx, reaproveitando as checagens do fetcher seguro: só http/https e endereços públicos, recusa endereço interno (inclusive após redirecionamento).
- Só páginas públicas de empresa (`/empresa/<slug>/`) e suas listas de reclamações. **Nunca** `/busca/`, `/respondendo/`, `/confieaqui/` nem `/reclamar/`. Leia o `robots.txt` antes e respeite.
- Plataformas iniciais em `config/radar_reclamacoes.yaml`: Hotmart, Kiwify, Eduzz, Monetizze, Braip, Ticto, Perfect Pay, Lastlink, Cakto, Yampi e Appmax. O Radar abre a página de cada empresa e confirma o slug; slug não confirmado fica `ativo: false`. O dono adiciona e remove plataformas pela interface.
- Ritmo: 1 requisição a cada 3 segundos, no máximo 10 páginas por plataforma por execução, timeout de 20 s, user-agent identificado e cache local.
- Na primeira execução, leia os termos de uso do Reclame Aqui e registre o resumo em `docs/radar_reclamacoes_termos.md`. **Se os termos proibirem coleta automatizada, a coleta automática fica desligada por padrão, o Radar usa o modo assistido e a interface avisa o motivo.**
- Bloqueio (403, 429), captcha ou página de verificação: **não tentar contornar**. Registrar o motivo, avisar na interface e passar aquela plataforma para o modo assistido (o dono salva a página no navegador e importa pelo botão **Importar página salva**).

**Dados (LGPD).** Guardar só plataforma, título sem dados pessoais, produto extraído, categoria, data, status (respondida ou não) e link. **Nunca** nome, cidade, e-mail ou telefone de consumidor. Todo texto passa pelo sanitizador existente (`escritorio/ia/privacidade_texto.py`) antes de salvar. Texto de reclamação nunca vai para criativo, post ou relatório público.

**Pipeline.**
1. Coletor: reclamações dos últimos 3 dias (configurável) de cada plataforma ativa.
2. Extrator de produto: regras primeiro (nomes entre aspas, "curso X", "produto X"), LLM local só para desempate; agrupa variações do mesmo nome por similaridade.
3. Classificador: acesso não liberado, reembolso, cobrança indevida, produto não entregue, propaganda enganosa, qualidade, suporte, outros. Regras primeiro, LLM só desempata.
4. Ranking por produto: volume_3d, volume_7d, crescimento contra a janela anterior, número de plataformas que citam, percentual de graves (propaganda enganosa, não entregue, cobrança indevida), `nota_oportunidade` de 0 a 100 com pesos em config e classe **OPORTUNIDADE**, **OBSERVAR**, **ALERTA** (graves acima do limite) ou **DADOS INSUFICIENTES** (menos de N reclamações).
5. Todo número com etiqueta medido ou estimado.

**Distribuição para os outros agentes** (pelo mecanismo de mensagens/tarefas do `orchestrator.py`; se não existir, criar uma fila interna no mesmo padrão):
- **Análise de Ofertas**: produtos OPORTUNIDADE com nome, plataformas, volume, crescimento e link de pesquisa na Biblioteca de Anúncios da Meta. Entram automaticamente na lista de análise.
- **Revisor de Risco**: produtos ALERTA com categorias graves e percentual.
- **Social Media**: nicho, categoria e ângulo do produto em alta. Nunca texto de reclamação.
- **Diretor**: resumo do dia (top 10, novidades, maiores crescimentos e alertas).
- **Mensageiro**: resumo curto pela fila existente com `flush()`. Cada envio registrado (data, destinatário, produto, status) e visível na interface. Sem reenvio do mesmo produto no mesmo dia. Produto ignorado pelo dono não é distribuído.

**Interface.** Tela **Radar** no menu lateral com Atualizar agora, Pausar, Configurar plataformas e Importar página salva; tabela do ranking com filtros (plataforma, classe, período 3/7/30 dias), ordenação e busca; painel do produto com volume por dia, categorias, plataformas e botões **Analisar oferta**, Abrir anúncios na Biblioteca, Abrir reclamações e Ignorar; indicador "X reclamações lidas nos últimos 3 dias" e horário da última atualização; agendamento diário configurável. Novo agente **Radar** no escritório, com mesa própria, acessório de lupa e destaque enquanto navega.

**Testes.** Fixtures HTML locais (página de empresa, lista de reclamações, página vazia, página bloqueada); extrator, classificador, fórmulas e classes; privacidade (nenhum dado pessoal no banco, log ou relatório); robots.txt e ritmo respeitados (rede simulada); 403/429/captcha caem para o modo assistido sem nova tentativa; distribuição (cada agente recebe só os campos previstos, sem duplicar no dia, ignorado não sai); interface sem janela (Atualizar fica desabilitado enquanto roda, filtros funcionam, Analisar oferta cria item na lista da Análise de Ofertas).

**Relatório.** `settings.reports_dir / "radar" / <data>.md` e `.json` com top 20, classe, números com etiqueta, plataformas, categorias e seção "Limitações" (páginas lidas, plataformas indisponíveis, coleta automática ou assistida).

**Bloco para o final do `AGENTS.md`:**

```
## Radar de Reclamações
- Especificação em docs/radar_reclamacoes.md.
- Navega sozinho no Reclame Aqui, só em páginas públicas de empresa; nunca /busca/. Ritmo de 1 requisição a cada 3 segundos e robots.txt respeitado.
- Se for bloqueado, cai para o modo assistido sem tentar contornar.
- Nunca guardar dado pessoal de consumidor; usar o sanitizador existente.
- Distribui resultados aos outros agentes pelo orquestrador, cada um recebendo só o que precisa.
```

Ao fim da etapa, rode uma atualização real com 2 plataformas e mostre o top 10, o resumo dos termos de uso, os slugs confirmados e o que foi distribuído para cada agente. Se o site bloquear, mostre o motivo e o fluxo do modo assistido funcionando com uma página salva.

## 7. ETAPA 5 — Tema de Natal

Conforme a seção TEMA DE NATAL de `docs/interface_escritorio.md`:
- `modo_natal` auto/ligado/desligado (padrão ligado) e botão na barra superior que alterna na hora.
- Decoração em pixel art original desenhada por código: árvore com pisca-pisca animado, presentes, guirlandas, luzinhas nas janelas, meias, enfeites e canecas nas mesas, neve do lado de fora das janelas (no máximo 150 partículas reaproveitadas). Só em tiles livres, sem bloquear caminhos.
- Gorro de Papai Noel em 6 agentes (lista editável em Configurações), acompanhando a cabeça em todas as direções e animações, com pompom balançando, sempre por cima do agente.
- Acentos natalinos discretos na interface. Desligar remove tudo sem reiniciar. Sprites pré-renderizados em cache.
- Testes: decoração só em tiles livres, alternância liga e desliga tudo, âncora do gorro correta, FPS médio de pelo menos 55 em 300 quadros (SDL dummy). Capturas com Natal ligado e desligado e correção visual.

## 8. ETAPA 6 — Revisão final

1. Procure e corrija, sempre com um teste que reproduz o problema antes: exceção sem tratamento no loop, thread que não encerra ao fechar, clique duplo possível, estado preso após cancelar, componente fora da janela nas 3 resoluções, cor ou tamanho fora dos tokens, TODO esquecido, número sem etiqueta, recusa de endereço interno que falha (redirecionamento relativo, IPv6, IPv4 mapeado, DNS para rede local), segredo em log ou prompt, dado pessoal de consumidor salvo pelo Radar.
2. Ponta a ponta pela interface (SDL dummy), com capturas de cada passo: o Radar atualiza → um produto OPORTUNIDADE vai para a Análise de Ofertas → a análise roda até o veredito → abre o relatório → "Gerar material original" é confirmado. Repita o fluxo colando um **link manual** na tela de Análise de Ofertas.
3. Rode a suíte inteira e o ruff nos arquivos tocados.
4. Relatório final em `docs/progresso.md` e na resposta: arquivos criados/alterados, como rodar o app (normal e `--classico`), capturas geradas, resumo dos termos do Reclame Aqui, slugs confirmados, o que cada agente recebeu do Radar e pendências.

## 9. Pronto quando

- O app abre na interface nova, todas as telas funcionam por botões e o layout fica correto nas 3 resoluções.
- O dono cola um link de oferta, os agentes trabalham visivelmente no escritório e o relatório sai com todo número etiquetado, sem erro na tela em nenhum dos casos de falha listados.
- O Radar coleta (ou cai para o modo assistido com motivo claro), ranqueia e distribui para os agentes.
- O modo Natal liga e desliga na hora sem derrubar o FPS.
- Suíte verde, ruff limpo, nada commitado.
