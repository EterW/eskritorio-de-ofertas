# ESCRITÓRIO DE OFERTAS

Aplicativo **desktop local** para Windows 11. Tudo roda no seu PC: escritório
2D em pixel art, agentes animados, chat com o Diretor via Ollama local,
pipeline de ofertas, caixa com teto rígido, criativos originais, mensageiro
com fila persistente, relatórios e plano diário.

**Nenhum dado sai do computador.** As únicas exceções são mensagens que você
mesmo enfileira e aprova para Telegram/Discord, e as chaves de API que você
mesmo configure.

---

## O que está pronto

### Fase 1 — Escritório e Diretor
- Janela desktop em `pygame-ce` + `pygame_gui` (não é site).
- Escritório isométrico desenhado por código: baias, monitores, quadro branco,
  sala de reunião, arquivos, porta e sala do Diretor.
- 12 funcionários simulados com estados, balões, movimento e painel de detalhes.
- Chat persistente com o Diretor usando Ollama local.
- Escolha automática de modelo por RAM/VRAM e fallback honesto quando o Ollama
  ou o modelo ainda não estão disponíveis.
- SQLite local com chat, tarefas, logs de agentes, ofertas, caixa e hardware.

### Fase 2 — Pipeline de ofertas
- `OfferCollector` recebe candidatos, valida contra schema, calcula score
  determinístico 0–100 e deduplica por ID estável (sha256 de nome|nicho|url).
- Pesos do score: comissão 30, preço 20, afiliado 20, região 15, sinais 15.
- Rejeições saem com motivo explícito; nada é inventado para "completar" a fila.
- Modo simulação (`[SIMULADO]`) quando não há conector real configurado.

### Fase 3 — Caixa e protocolo de teste
- Semântica explícita: `pocket` = dinheiro em caixa, `available` = disponível
  para gastar, `pocket_cap` = cota.
- `deposit()` = aporte do dono (não é lucro). `credit()` = receita confirmada
  (é lucro). Receita a receber só entra em `receivable`.
- Teste de 7 dias por oferta, com tetos de gasto total e limite diário.
- Decisões nos checkpoints dia 2, 4 e 7. Sem decisão no dia 7 o teste não é
  considerado comprometente.

### Fase 4 — Mensageiro
- Fila persistente em `dados/mensagens.json`, com fingerprint contra duplicatas.
- Conectores Telegram (token + chat_id) e Discord (webhook).
- **Nada sai sem `flush()` explícito.** O botão ENVIAR processa a fila; sem
  conector configurado as mensagens ficam como pendentes.

### Fase 5 — Criativos e compliance
- `CreativeBrief` → `CreativeDraft`: criativos originais, sem copiar material
  de terceiros.
- `ComplianceChecker` barra promessa de ganho garantido, claims sem lastro e
  linguagem enganosa antes de qualquer publicação.

### Fase 6 — Relatórios e planejamento
- Relatório diário em HTML + Markdown + JSON gravados em `relatorios/`.
- Plano diário com 11 tarefas, dependências entre agentes e briefing em texto.
- Histórico de planos persistido no SQLite.
- Botões de ação rápida: COLETAR, PLANO, RELATÓRIO, FILA, ENVIAR.

### Sempre local
- Importação de métricas por CSV/XLSX (Meta Ads) via chat (`/importar`) ou
  arrastando o arquivo para a janela.
- Coleta pública desativada por padrão; sem chave, nenhuma requisição sai.

---

## Requisitos

- Windows 11.
- Python 3.12 (`py -3.12 --version`).
- Ollama instalado para a IA local. Ele não é iniciado automaticamente.

## Instalação rápida

Dê dois cliques em `instalar.bat`. Ele cria o `.venv`, instala o
`requirements.txt` e valida a instalação.

Ou no PowerShell, dentro da pasta do projeto:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Instalador completo (com Ollama, modelos e atalho na Área de Trabalho):

```powershell
powershell -ExecutionPolicy Bypass -File .\.env.age.example
```

Depois, dê dois cliques em `iniciar_escritorio.bat`. Também funciona pelo
PowerShell:

```powershell
.\.venv\Scripts\python.exe -m escritorio.app
```

A primeira execução cria `dados/escritorio.db` e `dados/logs/escritorio.log`.

## Preparar o Ollama (gratuito)

1. Instale o Ollama no Windows.
2. Abra um terminal e deixe o servidor rodando.
3. Baixe somente o modelo recomendado. Em um PC com GPU de 8 GB ou mais:

```powershell
ollama pull qwen3:8b
```

Em PC sem GPU ou com menos VRAM, o painel indicará um modelo menor. O comando
`ollama list` mostra os modelos já instalados. O aplicativo nunca baixa um
modelo sem você pedir e a IA só é carregada quando o chat é usado.

Sem Ollama o app continua funcionando em **modo simulação**: os dados ficam
marcados como simulados e nenhum número de venda é inventado.

## Comandos do chat

| Comando | O que faz |
| --- | --- |
| `/importar <arquivo.csv\|xlsx>` | Importa métricas de Meta Ads |
| `/coletar [n]` | Roda uma coleta de ofertas (padrão: 8) |
| `/teste <id_oferta>` | Abre o protocolo de 7 dias |
| `/gasto <teste_id> <valor> [motivo]` | Registra gasto do teste |
| `/decisao <teste_id> <dia> <decisao>` | Registra decisão do checkpoint |
| `/deposito <valor> [motivo]` | Aporte do dono: entra no bolso, **não** vira lucro |
| `/receita <valor> [motivo] [receber]` | Receita confirmada: entra como lucro |
| `/relatorio` | Gera o relatório diário |
| `/plano` | Gera o plano do dia |
| `/alertar [canal] <mensagem>` | Enfileira mensagem (não envia) |
| `/enviar` | Processa a fila e envia o que estiver configurado |

Sem aporte do dono não há como gastar: o caixa começa em zero e o protocolo de
teste só libera gasto depois de `/deposito`.

## Controles

- Clique em um funcionário: abre o painel com tarefa, status, fontes/ações e
  botão de pausar/retomar.
- Chat: digite e pressione **Enter** ou **ENVIAR**.
- Botões de ação rápida na faixa acima do chat: COLETAR, PLANO, RELATÓRIO,
  FILA e ENVIAR.
- `+`/`-`: aumenta ou diminui a escala da janela.
- `Esc`: fecha o aplicativo (toque duas vezes para sair).
- Arraste um CSV ou XLSX para a janela para importar métricas.

## Segredos (opcional)

Copie `.env.example` para `.env` e preencha apenas o que usar:

```text
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
DISCORD_WEBHOOK_URL=
META_ACCESS_TOKEN=
HOTPART_CLIENT_ID=
HOTPART_CLIENT_SECRET=
SERPAPI_KEY=
```

Sem esses valores o app funciona normalmente: Telegram/Discord ficam como
"SEM CONECTOR" no painel e a fila apenas acumula.

## Testes

A suíte é totalmente offline e simula o Ollama; não envia mensagens reais:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Verificação rápida sem abrir a janela:

```powershell
.\.venv\Scripts\python.exe -m escritorio.app --self-test
```

Smoke visual do painel (gera `dados/smoke_painel.png`):

```powershell
.\.venv\Scripts\python.exe escritorio\testes\smoke_painel.py
```

## Estrutura

```text
escritorio/
  app.py                 ponto de entrada
  config/                configurações e logging
  dados/                 SQLModel, SQLite e repositório
  ia/                    hardware, Ollama, schemas e Diretor
  metricas/              importador CSV/XLSX e analista de métricas
  crm/                   comandos de CRM
  orquestrador/          asyncio, simulação de agentes e eventos
    offers.py            pipeline de ofertas e score
    treasury.py          caixa, meta e protocolo de teste
    messenger.py         fila de mensagens e conectores
    creative.py          criativos originais e compliance
    reports.py           relatórios HTML/MD/JSON
    planner.py           plano diário, dependências e briefing
  ui/                    pygame, pygame_gui, cena e painel
  testes/                testes pytest offline
```

## Limites garantidos

- Nenhum dado pessoal sai do computador sem ordem explícita.
- Nenhuma venda, receita ou métrica é inventada; ausência vira zero ou "—".
- Nenhum criativo é copiado de terceiros; os briefs são originais.
- O teto de gasto do protocolo é R$ 150 e é bloqueado no código, não só na tela.
- Nenhuma mensagem é enviada sem `flush()` explícito do dono.
