# Progresso — apex-zero (continuação no Claude Code)

Retome por aqui se a sessão for interrompida. Cada etapa registra: o que foi
feito, arquivos, resultado dos testes e próximo passo.

## ETAPA 0 — Preparação (concluída em 2026-12-02)

- Criado `CLAUDE.md` (`@AGENTS.md` + ponteiro para este arquivo).
- Suíte: **883 passed, 3 skipped** (o diagnóstico antigo dizia 619; a suíte cresceu com NSI e Social).
- Agentes registrados em `orquestrador/agents.py`: **14** (13 originais + `social`). O Radar será o 15º no
  código (a especificação o chama de "agente 14", contando 13 + Radar).

### Levantamento do núcleo NSI

| Peça | Estado | Onde |
|---|---|---|
| Parser `NSI <url> [obs]` e níveis 1/2/3 | existe | `ia/nsi_comando.py` (`interpretar_nsi`, `extrair_nivel`) |
| Fetcher seguro (só http/https, recusa interno, redireciona manualmente) | existe | `ia/nsi_fetcher.py` (`FetcherSeguro`, `checar_url_publica`) |
| Coletor | existe | `orquestrador/nsi_coletor.py` (`ColetorNSI`) |
| Analista de Tráfego e Escala | existe | `orquestrador/nsi_trafego.py` (`AnalistaTrafego`) |
| Estimador e Orçamento (fórmulas da especificação) | existe | `orquestrador/nsi_estimador.py` (`EstimadorNSI`, `OrcamentistaNSI`) |
| Revisor de Risco + Red Team | existe | `orquestrador/nsi_veredito.py` (`RevisorRisco`), `nsi_redteam.py` |
| Estrategista | existe | `orquestrador/nsi_estrategista.py` |
| Veredito | existe | `orquestrador/nsi_veredito.py` (`VeredictadorNSI`) |
| Material original (só após confirmação) | existe | `orquestrador/nsi_material.py` |
| Relatório MD/JSON em `reports_dir/ofertas` | existe | `orquestrador/nsi_relatorio.py` |
| Fila de eventos de progresso + cancelamento | existe | `nsi_pipeline.py` (`PipelineNSI`, `RunnerPipelineNSI`, `EventoProgresso`); orquestrador emite `nsi_progresso` |

### O que falta (vai para a ETAPA 3)
- Mapa etapa do NSI → agente do escritório (para destacar quem trabalha) — não existe.
- Redirecionamento com `Location` relativo é recusado como "esquema não permitido" (deveria resolver contra a URL atual e checar o host).
- Ligação da nova tela de Análise de Ofertas ao pipeline (a UI atual só tem o comando no chat).
- Checagem de IP no momento da conexão (DNS que muda entre checagem e conexão) — avaliar na ETAPA 6.

Próximo passo: ETAPA 1 (fundação da interface).

## ETAPA 1 — Fundação da interface (concluída em 2026-12-02)

Suíte: **983 passed, 3 skipped**; ruff limpo em `escritorio/ui`, `escritorio/servicos` e nos testes novos.

### Feito (antes da pausa)
- `docs/arquitetura_ui.md`, `ui/tokens.py`, tema unificado em `ui/tema.py`, `ui/layout.py`, `ui/trabalhos.py`,
  `ui/erros.py`, `ui/prefs.py`, `ui/estado.py`, 14 componentes em `ui/componentes/`, serviços `nsi`, `relatorios`,
  `agentes`, telas `escritorio`, `ofertas`, `relatorios`, `agentes`.

### Feito (retomada)
- `servicos/configuracoes.py`: edição de YAML **linha a linha** (`editar_yaml`, preserva comentários, CRLF e ordem),
  campos tipados com validação inline (fração, número, inteiro, escolha, horário, lista de agentes), Salvar,
  Descartar, Restaurar padrão, `alternar_natal`, `natal_ativo(modo, data)`. Cria `config/interface.yaml`
  (modo Natal, agentes com gorro) e `config/radar_reclamacoes.yaml` (coleta, agendamento, ranking, 11 plataformas).
  Reaproveita o parser do projeto (sem PyYAML, sem dependência nova).
- `ui/telas/configuracoes.py`: grupos em cartões (Interface e Natal, Material original, Fontes de ofertas ativas,
  Premissas, Radar), interruptores, segmentado, campos validados ao digitar, Salvar/Descartar/Restaurar (com
  confirmação), Ctrl+S.
- `ui/aplicacao.py` (janela principal, `pygame.Window`): topo (nome, tela, atividade dos agentes, botão Modo Natal,
  relógio), menu lateral (ícone + texto ≥ 1440 px, só ícone abaixo, atalho 1–6), centro, painel direito
  contextual, barra inferior (status da máquina de estados, última ação, atalhos), chat recolhível com o Diretor.
  Despacho `tela:acao` sempre via `CentralErros.protegido`; diálogo modal (Esc/Enter); toasts com "Ver detalhes";
  tooltip com atraso; foco de campos (Tab, Esc); Ctrl+N, Ctrl+V, F11, 1–6; tela que quebra ao desenhar vira estado
  de erro com "Tentar de novo" (sem enxurrada de avisos); encerramento cancela trabalhos, junta threads, salva prefs.
- `ui/shell.py` (molduras), `ui/area_transferencia.py` (SDL + reserva local do Windows),
  `servicos/container.py` (`Servicos`, `criar_servicos`), `ServicoAgentes.animar`, `Executor.rodando_agora`,
  `TelaBase.mouse/campos`.
- `escritorio/app.py`: abre a interface nova; `--classico` (e `--self-test`/`--scale`) abrem a antiga.
- Correções visuais vistas nas capturas: dica do estado vazio quebra em até 3 linhas, atalho do menu alinhado,
  campo sem foco mostra o começo do texto.

### Testes
- `test_servico_configuracoes.py` (29) e `test_ui_aplicacao.py` (29): criar o app, trocar todas as telas por
  menu e teclas, layout sem corte/sobreposição em 1280x720, 1600x900 e 1920x1080 (todas as telas), menu compacto,
  exceção em ação → aviso + log, tela que quebra ao desenhar, diálogo modal, Natal, chat, foco, Ctrl+N,
  encerramento com threads juntas e prefs salvas.
- `testes/apoio_ui.py`: montagem do app real com pipeline falso (sem rede) para os testes de interface.
- Capturas: `python escritorio/testes/captura_telas.py` (nova, 3 resoluções) e `--classico`. Saída em
  `relatorios/ui_screenshots/`. Custo medido: ≤ 7 ms/frame em 1920x1080 (escritório), ~3 ms nas demais.
- Fumaça do app real (orquestrador ligado, SDL dummy): abre, roda, fecha com 0 threads vivas.

### Próximo passo
ETAPA 2 — telas completas: Análise de Ofertas com link manual robusto, Escritório, Relatórios, Agentes, sprites.

## ETAPA 2 — Telas completas (concluída em 2026-12-02)

### Feito
- **Análise de Ofertas (link manual)**: campo grande "Cole aqui o link da oferta" + Colar (Ctrl+V de qualquer tela);
  validação inline enquanto digita (vazio só ao analisar; sem http/https; texto que não é link; endereço interno),
  link aceito no meio de uma frase (o resto vira observação); campo de observações → "informado pelo dono"
  (`vi 40 anúncios ativos, no ar há 12 dias, 5 versões` vira sinais com etiqueta `informado`); Nível 1|2|3;
  Analisar (desabilitado rodando) e Cancelar (interrompe e restaura); stepper com etapa · agente; cartões
  com etiqueta em todo número (medido/estimado/informado/indisponível — indisponível sempre com o motivo) e
  cartão "Fontes e limitações"; ações Abrir relatório completo, Copiar resumo, Salvar na lista, Gerar material
  original (com confirmação), Nova análise; lista de ofertas (Adicionar, Remover, Analisar, Analisar todas, fila
  com status, lê `dados/ofertas_inbox.txt`). Janela baixa: Etapas | Lista em abas; janela estreita: rótulos curtos
  com nome completo no tooltip.
- **Robustez** (cada uma com teste e mensagem clara): sem internet, DNS que não resolve, timeout, 403/429/captcha/
  503 (`diagnosticar_resposta`), redirecionamento relativo resolvido e redirecionamento para endereço interno
  recusado, página sem preço (indisponível + motivo), Ollama desligado (etapas sem IA seguem; limitações dizem o
  que faltou), cancelar no meio, clique duplo, mesmo link duas vezes, exceção inesperada em qualquer etapa (aviso
  com "Ver detalhes" + traceback redigido no `app.log`; etapa marcada como erro; app segue aberto).
- **Agente da etapa no escritório**: `ServicoAgentes.definir_destaques` — quem trabalha na etapa atual (análise ou
  Radar) aparece TRABALHANDO com a tarefa, senta na mesa, monitor aceso e halo.
- **Relatórios**: filtro por tipo (Ofertas/Radar/Social/Diário) além do veredito.
- **Sprites v5** (`ui/sprites/gerador.py`, `VERSAO = 5`): item da função (prancheta Verificador/Compliance,
  calculadora Tesoureiro/Números, gráfico Analista, lupa Radar, fone Mensageiro/Social), olhos de 2 px, sombra
  lateral na roupa, animação "alongando"; pausas variadas (café, telefone, alongar) defasadas por agente; rótulos
  desviam dos ícones de estado (pausado / esperando você / erro); visual próprio para `social` e `radar`.
- Capturas: `relatorios/ui_screenshots/<res>_08_ofertas_resultado.png` (análise real sobre página fixa, sem
  rede) e `sprites_closeup.png`.

### Arquivos
Novos: `servicos/nsi.py` (Notificacao, extrair_link, observações), `testes/test_servico_nsi.py`,
`testes/test_ui_ofertas.py`, `testes/test_nsi_robustez.py`, `testes/test_servico_relatorios.py`,
`testes/test_sprites_v5.py`. Alterados: `ia/nsi_fetcher.py`, `ia/nsi_comando.py` (`parametros_das_observacoes`),
`orquestrador/nsi_coletor.py` (motivo da falha), `orquestrador/nsi_pipeline.py` (`detalhe_erro`,
`etapa_com_erro`, `sinais_informados`), `servicos/agentes.py`, `servicos/relatorios.py`, `ui/aplicacao.py`,
`ui/telas/ofertas.py`, `ui/telas/relatorios.py`, `ui/telas/escritorio.py`, `ui/componentes/botao.py` (`nome`),
`ui/scene.py`, `ui/sprites/gerador.py`, `testes/captura_telas.py`.

### Testes
Suíte: **1053 passed, 3 skipped**; ruff limpo nos arquivos tocados.

### Próximo passo
ETAPA 3 — conferir mapa etapa→agente, IPv6/DNS na conexão, fila de eventos tela↔pipeline, thread `vigiar`,
etiquetas no relatório e teste ponta a ponta com URL pública real.

## ETAPA 3 — Pipeline ligado e seguro (concluída em 2026-12-02)

### Feito
- Mapa etapa → agente (`AGENTE_POR_ETAPA`) e destaque no escritório: ligados na ETAPA 2 (a tela de Ofertas usa o
  pipeline pelo `Executor` com fila de eventos).
- Fetcher: `Location` relativo resolvido e destino rechecado (ETAPA 2); IPv4 mapeado em IPv6, 6to4, ULA, link-local
  e multicast recusados; **checagem do IP na hora da conexão**: `BackendSeguro` (httpcore) resolve de novo, recusa
  se qualquer IP for interno e conecta direto no IP checado (DNS rebinding não leva à rede local; TLS segue com o
  nome do site). `TransporteSeguro` é o padrão quando nenhum transporte é injetado; proxy do ambiente ignorado.
- Leitura em streaming com teto (`max_bytes`): página gigante não enche a memória.
- `orchestrator._handle_nsi`: o vigia de progresso (`vigiar_progresso`) termina com o marcador `FIM_PROGRESSO`
  posto no `finally` da análise; falha ao emitir não mata o vigia.
- Relatório: todo "indisponível" diz o motivo; números com etiqueta (`[medido]`, `[estimado]`,
  `[informado_pelo_dono]`) inclusive nota do veredito, HTTP status, nível, CNPJ, contas, cenários, orçamento,
  valores em dinheiro do plano e fontes das tabelas; números de campanha informados pelo dono aparecem como tais.
  `linhas_sem_etiqueta()` verifica a regra.
- Ponta a ponta real (opt-in `APEX_TESTES_NSI_LIVE=1`): `https://example.com/` nível 3 → relatório MD/JSON com
  `HTTP status: 200 [medido]`, `Preço: indisponível — <motivo>` e nenhuma linha de dado sem etiqueta.

### Arquivos
Novos: `testes/test_nsi_conexao.py`, `testes/test_nsi_relatorio_etiquetas.py`, `testes/test_nsi_vigia.py`.
Alterados: `ia/nsi_fetcher.py`, `orquestrador/nsi_relatorio.py`, `orquestrador/orchestrator.py`,
`testes/test_nsi_live.py`.

### Testes
Suíte: **1088 passed, 4 skipped** (os 4 de rede real passam com `APEX_TESTES_NSI_LIVE=1`); ruff limpo.

### Próximo passo
Nenhum: ETAPAS 0–6 concluídas. Pendências abaixo.

## ETAPA 6 — revisão final (2026-12-02) — concluída

Cada correção começou por um teste que reproduzia o problema (`test_revisao_final.py`, 14 casos).

- **Thread que não encerrava:** o Radar dormia os 3 s do ritmo sem olhar o cancelamento, e fechar o app no
  meio da espera passava do limite de encerramento. A espera agora é em fatias de 0,1 s e não busca nada
  depois de cancelado.
- **Rótulo cobrindo outro agente:** o rótulo do Radar cobria o corpo do Tendências. `posicionar_rotulos`
  agora trata o corpo dos outros agentes (`area_corpo`) como obstáculo e tem mais posições candidatas. A
  pendência da ETAPA 3 está fechada.
- **Recusa de endereço interno** (já funcionava, agora coberta por teste): redirecionamento relativo,
  redirecionamento sem esquema (`//127.0.0.1`, `//[::1]`, metadata), `[::1]`, `[::ffff:127.0.0.1]`,
  `2130706433`, `0x7f000001`, `127.1` e `localhost`.
- **LGPD no Radar:** nenhum arquivo gravado (reclamações, envios, caixa, relatório) contém nome, e-mail,
  telefone ou CPF da página salva.
- **Cancelar importação:** não deixa estado preso e permite começar de novo.
- **Varreduras:** sem TODO/FIXME no código; layout das 6 telas sem corte nem sobreposição nas 3 resoluções
  (`test_ui_aplicacao`); números do Radar e do relatório etiquetados.
- **Ponta a ponta pela interface** (`test_e2e_interface.py` + `apoio_e2e.py`, também em
  `captura_telas.capturar_e2e()`), com dados em pasta temporária:
  1. Radar: "Atualizar agora" explica o modo assistido;
  2. importar a página salva;
  3. "Foco Total" vira OPORTUNIDADE (nota 69 [estimado]) e entra na lista de ofertas;
  4. "Abrir anúncios" abre a Biblioteca, o dono cola o link escolhido e a análise vai até o veredito
     (TESTAR COM CAUTELA, 63/100);
  5. relatório aberto;
  6. "Gerar material original" confirmado e gerado.
  Depois, o mesmo fluxo com um link colado à mão.

### Relatório final

**Como rodar:** `.venv\Scripts\python -m escritorio.app` (interface nova) ou
`.venv\Scripts\python -m escritorio.app --classico` (interface antiga). Testes:
`.venv\Scripts\python -m pytest escritorio/testes`.

**Arquivos criados (ETAPAS 4–6):**
- `escritorio/servicos/radar.py`
- `escritorio/ui/telas/radar.py`
- `escritorio/ui/natal.py`
- `escritorio/orquestrador/radar_coletor.py`, `radar_analise.py`, `radar_distribuicao.py`, `radar_relatorio.py`
- `escritorio/ia/privacidade_texto.py`
- `docs/radar_reclamacoes.md`, `docs/radar_reclamacoes_termos.md`
- testes: `test_radar_coletor.py`, `test_radar_analise.py`, `test_radar_distribuicao.py`,
  `test_radar_relatorio.py`, `test_servico_radar.py`, `test_ui_radar.py`, `test_natal.py`,
  `test_revisao_final.py`, `test_e2e_interface.py`, `apoio_e2e.py`
- fixtures em `escritorio/testes/fixtures/radar/`

**Alterados:**
- `servicos/nsi.py` (sugestões do Radar na lista), `servicos/container.py` (Radar e `destinos_radar`),
  `servicos/configuracoes.py` (padrões conservadores do Radar)
- `ui/aplicacao.py` (tela Radar, agenda, `ctx.natal`), `ui/telas/ofertas.py`, `ui/telas/escritorio.py`,
  `ui/telas/base.py`
- `ui/scene.py` (Natal, gorros, rótulos), `ui/planta.py` (constantes da parede),
  `ui/sprites/gerador.py` (`topo_cabeca`, `indice_quadro`)
- `orquestrador/agents.py` (agente 15 "radar" em (225, 245))
- `config/radar_reclamacoes.yaml`, `AGENTS.md`
- testes: `apoio_ui.py`, `captura_telas.py`, contagens de agentes em `test_fase0.py`,
  `test_orchestrator.py`, `test_fase_i4.py`, e `test_ui_aplicacao.py`, `test_ui_ofertas.py`,
  `test_servico_nsi.py`

**Capturas** (`relatorios/ui_screenshots/`):
- `<res>_01..11_*.png` nas 3 resoluções: telas, resultado da análise, Radar, escritório com e sem Natal;
- `e2e_01..05_*.png` (11 passos do ponta a ponta);
- `natal_closeup.png`, `sprites_closeup.png`.

**Termos do Reclame Aqui:** não puderam ser lidos (HTTP 403, desafio Cloudflare). O robots.txt permite
`/empresa/` e proíbe `/busca/`, `/respondendo/`, `/confieaqui/` e `/reclamar/`. Coleta automática
desligada; o fluxo principal é o modo assistido.

**Slugs confirmados:** nenhum na config real. A tentativa real com Hotmart e Kiwify foi bloqueada antes de
qualquer página de empresa abrir. Os slugs se confirmam na primeira importação de página salva.

**O que cada agente recebe do Radar:**
- Análise de Ofertas: OPORTUNIDADE na lista, como "(Radar)";
- Revisor de Risco: ALERTA, com produto, plataformas, % graves e categorias;
- Social Media: nicho, categoria e ângulo;
- Diretor: resumo do dia;
- Mensageiro: resumo curto pela fila LOCAL com `flush_messages()`.
- No ponta a ponta: Foco Total → Análise de Ofertas; resumo → Diretor e Mensageiro.

**Suíte:** 1187 passaram, 4 pulados (rede real, só com variável de ambiente). Ruff limpo nos arquivos
tocados. Nada commitado.

### Pendências
- O parser do Reclame Aqui só foi validado com fixtures, porque a página real está atrás do Cloudflare. A
  primeira importação real pode precisar de ajuste no seletor.
- A sugestão do Radar continua na lista depois de o dono analisar a página escolhida (remove-se com
  "Remover").
- `captura_telas.capturar_nova()` (passo 08) grava o relatório de exemplo no `reports_dir` real, como já
  fazia antes.
- 3 avisos F841 antigos do ruff em `test_fase0.py`, fora do escopo.

## ETAPA 5 — tema de Natal (2026-12-02) — concluída

- Novo `escritorio/ui/natal.py`: decoração em pixel art desenhada por código e pré-renderizada.
  - Árvore com pisca-pisca em 4 fases e presentes, no canto livre da sala de reunião.
  - Guirlanda, luzinhas nas janelas e meias numa faixa cacheada por fase.
  - Neve só nos vidros: 150 partículas criadas uma vez e reaproveitadas.
  - Enfeite, caneca ou presente em cada mesa.
  - Gorros cacheados (2 orientações × 3 posições do pompom), ancorados por quadro via
    `gerador.topo_cabeca()` / `indice_quadro()`.
- A cena recebe `natal` e `gorros` no `draw`; com o modo desligado, nada do Natal é desenhado. O `Contexto`
  ganhou `natal`, atualizado a cada quadro, e a tela do Escritório passa `config.agentes_com_gorro()`. O
  gancho vazio `TelaEscritorio.decoracao` foi removido. As constantes da parede (passo, painéis, janela)
  foram para `planta.py`.
- Já existiam: `modo_natal` auto/ligado/desligado (padrão ligado), botão na barra superior, acentos da
  interface e a lista de gorros editável em Configurações.
- Testes (`test_natal.py`, 14):
  - pegadas em tiles livres e fora de todos os caminhos (assentos, vagas, porta, copa, bebedouro, sofá,
    salas, lugares da reunião, fila do Diretor);
  - neve ≤ 150 e reaproveitada;
  - liga, desliga e a imagem volta idêntica;
  - âncora do gorro em todas as animações e quadros;
  - cache do gorro;
  - FPS médio ≥ 55 em 300 quadros (SDL dummy);
  - botão da barra.
- Capturas: `1600x900_10_escritorio_natal.png`, `_11_escritorio_sem_natal.png`, `natal_closeup.png`.
  Corrigido nelas: meias sobre a parede da sala de reunião. Suíte: 1172 passaram, 4 pulados; ruff limpo.

## ETAPA 4 — Radar de Reclamações (2026-12-02) — concluída

- Termos do Reclame Aqui ilegíveis (HTTP 403, desafio Cloudflare em todas as páginas). Resumo e robots.txt em
  docs/radar_reclamacoes_termos.md. Por isso: `coleta.automatica: false` e plataformas `ativo: false`,
  `modo: assistido`, com o motivo registrado. A tela explica o motivo no topo.
- Módulos: orquestrador/radar_coletor.py, radar_analise.py, radar_distribuicao.py, radar_relatorio.py;
  servicos/radar.py (ServicoRadar); ui/telas/radar.py (atalho 3); ia/privacidade_texto.py. Especificação em
  docs/radar_reclamacoes.md; bloco no AGENTS.md.
- Agente 15 "Radar" (lupa) com mesa própria em (225, 245); as vagas de contratação continuam 2.
- Sugestões OPORTUNIDADE entram na lista de ofertas como "<produto> (Radar)". "Abrir anúncios" abre a
  Biblioteca e o item não entra em "Analisar todas". Revisor de Risco, Social e Diretor recebem pela
  dados/caixa_agentes.json; o Mensageiro, pela fila LOCAL com flush_messages().
- Atualização real (Hotmart e Kiwify): as duas foram bloqueadas (403 Cloudflare) e passaram ao modo assistido,
  sem nova tentativa. O fluxo assistido com páginas salvas de exemplo leu 5 reclamações, ranking de 3
  produtos (todos DADOS INSUFICIENTES pelo volume pequeno), e o resumo foi para Diretor e Mensageiro.
- Limitação: o parser só foi validado com fixtures locais, porque a página real não pôde ser vista.
- Testes novos: test_servico_radar.py, test_ui_radar.py, test_radar_relatorio.py, mais um caso em
  test_ui_ofertas.py. Suíte: 1158 passaram, 4 pulados. Ruff limpo nos arquivos tocados (3 avisos F841 antigos
  continuam em test_fase0.py).

### Pendências anotadas para a ETAPA 6
- (Resolvida na ETAPA 6) Rótulos de agentes podiam cobrir o sprite de um vizinho.
