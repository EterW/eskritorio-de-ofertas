# Arquitetura da interface do Escritório

## Camadas (de baixo para cima; cada uma só importa as de baixo)
| Camada | Onde | Papel |
|---|---|---|
| domínio | `escritorio/orquestrador/` (NSI, radar, ofertas, agentes) | Regras e pipelines. Sem pygame. |
| serviços | `escritorio/servicos/` | Fachadas que a UI usa: `ServicoNSI`, `ServicoRelatorios`, `ServicoAgentes`, `ServicoRadar`. Rodam trabalho longo no `Executor` e devolvem estado pronto para desenhar. A UI nunca chama rede ou LLM direto. |
| ui | `escritorio/ui/tokens.py`, `tema.py`, `componentes/`, `layout.py`, `telas/` | Desenho imediato (cada frame) a partir de estado; registra cliques/tooltips no `Quadro`. |
| app | `escritorio/ui/aplicacao.py`, `estado.py`, `trabalhos.py`, `erros.py`, `prefs.py` | Loop, máquina de estados, atalhos, fila de eventos, persistência de preferências. |

`escritorio/ui/app.py` (`OfficeApp`) é a interface antiga; continua acessível por `python -m escritorio.app --classico` enquanto a nova cobre tudo.

## Fluxo de eventos
```
pygame.event ─► Aplicacao.processar_evento
                 ├─ diálogo aberto? → só o diálogo recebe (Esc fecha, Enter confirma)
                 ├─ atalhos globais (Ctrl+N, Ctrl+V, F11, 1–6, Esc)
                 ├─ campo com foco recebe TEXTINPUT/teclas
                 └─ clique → Quadro.clique_em(pos) → despachar(acao, dado)
despachar ─► erros.protegido(tela.acao)  (exceção → app.log + toast "Ver detalhes")
tela.acao ─► servico.iniciar(...) ─► Executor.submeter(job) ─► thread
thread ─► fila EventoTrabalho(progresso | concluido | erro | cancelado)
cada frame: Aplicacao.consumir_eventos() → servico.ao_evento(...) → estado → próximo desenho
orquestrador (agentes, chat) ─► queue OfficeEvent ─► consumir_eventos() → snapshot / chat
```

## Máquina de estados da aplicação (`estado.py`)
```
INICIANDO ──pronto──► PRONTO ──diálogo──► DIALOGO ──fechar──► PRONTO
                       │  ▲
              trabalho │  │ fim/cancelar (todos os trabalhos)
                       ▼  │
                      OCUPADO   (a UI continua viva; só os botões da ação ficam desabilitados)
qualquer ──fechar janela──► ENCERRANDO (cancela trabalhos, junta threads, salva prefs)
```

## Mapa de telas (menu lateral, teclas 1–6)
1. **Escritório** — canvas isométrico (zoom na roda, arrastar), agente selecionado no painel direito, botões flutuantes.
2. **Análise de Ofertas** — URL + Colar, nível 1/2/3, Analisar/Cancelar, stepper, cartões de resultado, inbox.
3. **Relatórios** — busca e filtro, visualizador, Abrir pasta, Exportar JSON, Excluir.
4. **Agentes** — grade com estado e Pausar/Retomar.
5. **Radar** — ranking de produtos citados no Reclame Aqui, filtros, painel do produto.
6. **Configurações** — interruptores e campos validados, Salvar, Restaurar padrão.

## Layout (`layout.py`, função pura `calcular_layout`)
Barra superior · menu lateral (texto ≥ 1440 px, só ícone abaixo) · área central · painel direito contextual
(recolhe abaixo de 1280 px) · barra inferior · chat recolhível (gaveta acima da barra inferior, dentro da área
central). Regiões nunca se sobrepõem; overlays (diálogo, toast, tooltip, menu) se posicionam dentro da área
livre e nunca sobre o cartão ou barra que os abriu.
