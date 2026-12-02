# Radar de Reclamações (agente 15)

Lê reclamações recentes de plataformas de infoproduto no Reclame Aqui e transforma em um ranking de produtos
"em alta": muito reclamados, mas com sinal de demanda. Distribui o resultado aos outros agentes, cada um
recebendo só o que precisa. Termos e robots.txt: veja [radar_reclamacoes_termos.md](radar_reclamacoes_termos.md).

## Módulos

| Peça | Arquivo |
| --- | --- |
| Coletor (URLs permitidas, robots, ritmo, cache, bloqueio → assistido, página salva) | `escritorio/orquestrador/radar_coletor.py` |
| Produto, categoria, agrupamento, ranking | `escritorio/orquestrador/radar_analise.py` |
| Distribuição aos agentes, registro de envios, caixa interna | `escritorio/orquestrador/radar_distribuicao.py` |
| Relatório diário (`<reports_dir>/radar/<data>.md` e `.json`) | `escritorio/orquestrador/radar_relatorio.py` |
| Serviço (thread, agenda, plataformas, ignorados, filtros) | `escritorio/servicos/radar.py` |
| Tela | `escritorio/ui/telas/radar.py` (atalho 3) |
| Redação de dado pessoal | `escritorio/ia/privacidade_texto.py` |
| Premissas | `config/radar_reclamacoes.yaml` |

## Coleta

- Só `https://www.reclameaqui.com.br/empresa/<slug>/` e `…/lista-reclamacoes/?pagina=N`. Nunca `/busca/`,
  `/respondendo/`, `/confieaqui/` ou `/reclamar/`. Reaproveita o `FetcherSeguro`, que recusa endereço
  interno, inclusive na hora da conexão.
- robots.txt lido uma vez por execução. Se não puder ser lido, nada é buscado.
- 1 pedido a cada 3 s (`intervalo_s`), até 10 páginas por plataforma por execução, timeout de 20 s, user
  agent identificado e cache local de 6 h.
- Se um slug não estiver confirmado, a primeira leitura abre `/empresa/<slug>/` e confere o canonical. Se a
  página não for da empresa, a plataforma fica desativada e o motivo é registrado.
- Diante de 403, 429 ou captcha, nada é repetido nem contornado. O Radar registra o motivo, avisa o dono e
  passa a plataforma para `modo: "assistido"`.
- **Estado atual: coleta automática desligada.** O site inteiro está atrás do desafio do Cloudflare e os
  termos não puderam ser lidos.

### Modo assistido (fluxo principal)

1. No navegador, abra `reclameaqui.com.br/empresa/<plataforma>/lista-reclamacoes/`.
2. Salve com Ctrl+S em `dados/radar_importar/` (o botão **Abrir pasta** leva até ela).
3. Clique em **Importar página salva**. A plataforma é reconhecida pelo canonical ou pelo nome do arquivo.
   Uma página de verificação do Cloudflare é recusada com explicação. Os arquivos lidos vão para
   `importadas/`, e o slug fica confirmado.

## O que é guardado (LGPD)

Só plataforma, título, produto, categoria, data, status e link público, em
`dados/radar_reclamacoes.json`, por 30 dias. Nome, cidade, e-mail, telefone, CPF ou CNPJ não são lidos. Se
aparecerem no título, `remover_dados_pessoais` troca por `[redigido]`. O texto das reclamações nunca vai
para criativo, post ou relatório público.

## Análise

- **Produto:** primeiro as regras (separadores e nome no começo do título). Em caso de dúvida, o LLM local
  desempata, e uma falha dele é ignorada. Nomes parecidos (similaridade de pelo menos 0,82, ou um contido
  no outro) viram um produto só.
- **Categoria** (regras, a primeira que casa): acesso não liberado, reembolso, cobrança indevida, produto não
  entregue, propaganda enganosa, qualidade, suporte, outros. São graves: acesso, cobrança, não entregue e
  enganosa.
- **Ranking:**
  - `volume_3d` e `volume_7d` são medidos.
  - `crescimento = (v3 − v3_anterior) / max(v3_anterior, 1)` é estimado.
  - `% graves` é medido.
  - `nota` (0–100) = `pv·min(1, v7/ref) + pc·crescimento limitado + pp·min(1, plataformas/3) + pg·(1 − graves)`,
    estimada. Os pesos ficam em `ranking:`.
- **Classes:** DADOS INSUFICIENTES (sem produto ou menos de `minimo_reclamacoes`), ALERTA (graves acima de
  `limite_graves`), OPORTUNIDADE (nota de pelo menos `oportunidade_min`) e OBSERVAR (o resto).

## Distribuição (pelo orquestrador)

| Destinatário | Recebe | Por onde |
| --- | --- | --- |
| Análise de Ofertas | OPORTUNIDADE: produto, plataformas, volume, crescimento, nota, link da Biblioteca de Anúncios | entra na lista de ofertas como "(Radar)"; "Abrir anúncios" leva à Biblioteca para o dono escolher a página |
| Revisor de Risco | ALERTA: produto, plataformas, % graves, categorias | caixa interna `dados/caixa_agentes.json` |
| Social Media | nicho, categoria e ângulo (sem nome de produto nem texto) | caixa interna |
| Diretor | resumo do dia | caixa interna |
| Mensageiro | resumo curto | fila do orquestrador, canal LOCAL (sem rede), com `flush_messages()` |

Todo envio fica em `dados/radar_envios.json` e aparece na tela e no relatório. O mesmo produto não é
reenviado ao mesmo destinatário no mesmo dia. Produto ignorado não é distribuído.

## Agenda

`agendamento.ativo` e `horario` (HH:MM): roda uma vez por dia, depois do horário, só se a coleta automática
estiver ligada e o Radar não estiver pausado.

## Tela

**Atualizar agora**, **Pausar/Retomar**, **Configurar plataformas** (adicionar com nome e slug, ativar,
remover com confirmação), **Importar página salva** e **Abrir pasta**. Abaixo deles:

- filtros de período (3/7/30 dias), plataforma e classe;
- busca e ordenação (nota, volume, crescimento, nome);
- o ranking;
- o painel do produto: números etiquetados, reclamações por dia, categorias, **Analisar oferta**, **Abrir
  anúncios na Biblioteca**, **Abrir reclamações**, **Ignorar** e o registro do que cada agente recebeu.

No topo ficam "X reclamações lidas nos últimos 3 dias", a última atualização e o motivo do modo atual.

## Limitações conhecidas

- O parser da lista foi validado só com fixtures locais (`escritorio/testes/fixtures/radar/`): a estrutura
  real da página não pôde ser vista por causa do bloqueio. Se o HTML salvo tiver outro formato, a
  importação pode ler 0 reclamações. A tela mostra isso e nada é inventado.
- As contagens são das páginas lidas, não do total do site.
