# ESPECIFICAÇÃO — Interface do Escritório (pygame-ce + pygame_gui) e tema de Natal

## OBJETIVO
Transformar a interface atual (amadora) numa aplicação desktop de aparência profissional e totalmente interativa. Todas as ações do sistema ficam em botões, menus, campos, diálogos e atalhos, sem depender de digitar comandos no chat. O escritório ganha decoração de Natal e agentes com gorro de Papai Noel.

## PADRÃO DE ENGENHARIA
- Trabalhe como engenheiro sênior: arquitetura limpa, código tipado (type hints), funções pequenas, nomes claros, sem código morto, sem TODO nem placeholder, sem números mágicos (constantes e tokens).
- Camadas separadas: dominio (regras e NSI), servicos (Ollama, fetch, relatórios), ui (telas, componentes, tema), app (loop, estado, eventos). A UI nunca chama rede ou LLM direto.
- Antes de codar, escreva docs/arquitetura_ui.md (1 página): camadas, fluxo de eventos, máquina de estados da aplicação, mapa de telas.
- Verifique a API real das versões instaladas de pygame-ce e pygame_gui (inspecione o pacote instalado). Não assuma assinaturas de memória.
- Use o linter/formatador que o projeto já tem. Se não houver, proponha ruff em requirements-dev.txt e avise antes de instalar.

## ROBUSTEZ (zero erros visíveis)
- Nenhuma exceção sem tratamento no loop principal: capturar, registrar em dados/app.log (com traceback) e mostrar toast com botão "Ver detalhes".
- Trabalho longo (NSI, LLM, fetch) sempre em thread de trabalho; a UI só consome eventos de uma fila. A interface nunca congela. Alvo de 60 FPS.
- Botão de ação fica desabilitado enquanto a ação roda (sem clique duplo). "Cancelar" interrompe de verdade e restaura o estado.
- Validar entradas antes de executar (URL válida, números em faixa) com mensagem inline ao lado do campo, não em popup.
- Estados vazio, carregando, erro e sucesso desenhados em cada tela.
- Janela redimensionável (mínimo 1280x720), layout responsivo, DPI alto. Fechar o app encerra threads e salva estado.
- Persistir preferências de UI (tela atual, modo Natal, tamanho da janela) em arquivo local.

## DESIGN SYSTEM
Tema escuro profissional. Um módulo de tokens (cores, espaçamentos, raios, tipografia) e o tema do pygame_gui (JSON) derivado dele. Nenhuma cor ou tamanho solto no código.
- Cores: fundo #0F1420; painel #171E2E; painel_alto #1E2740; borda #2A3550; texto #E6EAF2; texto_suave #8F9BB3; destaque #4C8DFF; sucesso #2ECC71; alerta #F5A524; perigo #FF5A5F; natal_vermelho #D7263D; natal_verde #1B7F4B; natal_dourado #F2C14E.
- Espaçamento: 4/8/12/16/24. Raios: 6 e 10. Tipografia em escala 12/14/16/20/28, fonte legível com fallback, o mesmo conjunto em todas as telas.
- Componentes reutilizáveis, um módulo cada: botão (primário, secundário, perigo, ícone), cartão, painel com título, badge de status, stepper de etapas, toast, diálogo de confirmação, tooltip, campo com validação, controle segmentado, lista com seleção, visualizador de texto rolável.
- Todo componente tem estados normal, hover, pressionado, foco e desabilitado, com contraste legível. Ícones simples desenhados por código ou sprites próprios e originais.
- Animações sutis (150 a 200 ms) em hover e troca de tela.

## LAYOUT
- Barra superior: nome do app, tela atual, indicador de atividade dos agentes, botão Modo Natal, relógio.
- Menu lateral: Escritório, NSI Ofertas, Relatórios, Agentes, Configurações (ícone + texto, item ativo destacado).
- Área central: tela atual. No Escritório, canvas isométrico com zoom (roda do mouse) e arrastar para mover.
- Painel direito contextual: detalhes do agente selecionado ou da análise atual, com botões de ação.
- Barra inferior: status, última ação, atalhos. O chat com Ollama vira um painel recolhível, secundário.

## TELAS E AÇÕES (tudo por botão)
Escritório: clicar num agente seleciona e abre o painel com nome, função, estado e botões (Ver trabalho atual, Pausar/Retomar, Abrir último relatório). Menu de contexto com clique direito. Botões flutuantes: Nova análise NSI, Abrir relatórios.
NSI Ofertas:
- Campo "URL da oferta" com botão Colar e validação inline; controle segmentado Nível 1 | 2 | 3 (padrão 3); botão primário "Analisar oferta"; botão "Cancelar".
- Stepper: Coletor → Tráfego e escala → Estimador → Revisor de Risco → Estrategista → Orçamento → Veredito. Cada etapa mostra pendente/rodando/ok/erro, e o agente correspondente é destacado no escritório enquanto trabalha.
- Resultado em cartões: Veredito (badge colorido e nota), Tráfego, Funil, Estimativas, Stack e rastreamento, Sinais de escala, Riscos, Como replicar, Orçamento de teste. Cada número mostra a etiqueta de origem/confiança. Cores dos badges: VALE TESTAR verde, TESTAR COM CAUTELA âmbar, NÃO VALE vermelho, DADOS INSUFICIENTES cinza.
- Ações do resultado: Abrir relatório completo, Copiar resumo, Salvar na lista, "Gerar material original" (diálogo de confirmação), Nova análise.
- Lista de ofertas (inbox): adicionar URL, remover, "Analisar selecionada", "Analisar todas" em fila, status por item.
Relatórios: lista com busca e filtro por veredito, visualizador rolável do .md, botões Abrir pasta, Exportar JSON e Excluir (com confirmação).
Agentes: grade dos 13 agentes com estado e botões Pausar/Retomar.
Configurações: interruptores e campos (Modo Natal auto/ligado/desligado, perguntar antes de gerar, fontes de ofertas ativas, premissas de estimativa com validação numérica, agentes com gorro), botões Salvar e Restaurar padrão.
Atalhos: Ctrl+N nova análise, Ctrl+V cola URL, Esc fecha diálogo, Enter confirma, F11 tela cheia, 1 a 5 troca de tela. Tooltip em todo botão de ícone.

## TEMA DE NATAL
- Config `modo_natal`: auto (1 dez a 6 jan) | ligado | desligado. Padrão: ligado. O botão na barra superior alterna na hora.
- Decoração do escritório, em pixel art original desenhada por código ou sprites próprios (sem personagens nem imagens de terceiros): árvore de Natal com pisca-pisca animado (vermelho, verde, dourado, ciclo suave), presentes embaixo da árvore e sobre mesas, guirlandas nas paredes e janelas, luzinhas em volta das janelas, meias penduradas, enfeites e canecas nas mesas, neve caindo do lado de fora das janelas (máx. 150 partículas, reaproveitando objetos).
- Gorro de Papai Noel em alguns agentes (padrão: 6 dos 13, lista fixa em config `agentes_com_gorro`, editável em Configurações). O gorro acompanha a cabeça em todas as direções e animações (âncora por frame), com pompom balançando levemente, sempre por cima do agente.
- Decoração só em tiles livres: não bloquear caminhos entre mesas nem sobrepor agentes ou móveis.
- Acentos de UI natalinos discretos com o modo ativo (detalhes em vermelho, verde e dourado, ícone de floco na barra superior). Desligar o modo remove tudo sem reiniciar.
- Pré-renderizar e cachear sprites. O modo Natal não pode derrubar o FPS.

## TESTES E QUALIDADE
- Rodar a interface sem tela (SDL_VIDEODRIVER=dummy, SDL_AUDIODRIVER=dummy). Testes: criar o app, trocar entre todas as telas, simular cliques nos botões principais e conferir estados (botão desabilitado durante a ação, cancelar restaura, validação inline).
- Teste de layout: nenhum componente fora da janela nem sobreposição indevida em 1280x720, 1600x900 e 1920x1080.
- Capturas de cada tela em relatorios/ui_screenshots/. Revisar e corrigir o que estiver desalinhado, cortado ou feio. As capturas devem seguir o caminho real de desenho (superfície base, escala, blit na janela, manager.update, manager.draw_ui).
- Teste de Natal: decoração só em tiles livres; alternar o modo liga e desliga tudo; âncora do gorro correta em todas as direções; FPS médio de pelo menos 55 em 300 quadros.
- Teste de robustez: exceção dentro de uma ação vira aviso na tela e registro em log, sem fechar o app.
- Suíte completa verde antes de entregar.

## PRONTO QUANDO
- O app abre, todas as telas funcionam por botões, a análise de ofertas roda de ponta a ponta pela tela, o modo Natal liga e desliga e os testes passam.
- Relatório final curto: arquivos criados/alterados, como rodar, capturas geradas e pendências.
