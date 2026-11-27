# Prompt — Novas fontes de dados reais para o Escritório de Ofertas

Copie tudo abaixo da linha e entregue para a IA.

---

Você é um engenheiro Python sênior. Vai trabalhar no projeto **Escritório de Ofertas**, em `D:\apex-zero` (Windows 11, PowerShell). É um escritório desktop em **Python 3.12 + pygame-ce 2.5.8 + pygame_gui**, com agentes de IA, banco **SQLModel/SQLite**, chamadas HTTP com **httpx** e um orquestrador asyncio rodando numa thread separada.

## Objetivo

Hoje **toda oferta que aparece no escritório é SIMULADA**. Quero ofertas **reais**, com evidência, vindas de fontes externas. Para isso:

1. Fazer os anúncios e produtos reais que os coletores já trazem **virarem ofertas de verdade** no pipeline.
2. Adicionar novas fontes, **uma por fase**.

## Leia antes de tocar em qualquer coisa

- `escritorio/coletores/base.py`
  - `CollectorBase`, com `_get_json`/`_post_json` (retry, 429, 5xx), `_create_ad`, `_create_niche_signal` e `_error_result`.
  - `erro_http_legivel(resp)` transforma um 4xx em mensagem curta **sem a URL**.
- Coletores atuais em `escritorio/coletores/`:
  - `meta_ads.py`: Graph API `ads_archive`. Está aguardando o dono confirmar identidade. **No Brasil, essa API só entrega anúncios políticos e sociais.**
  - `hotmart.py`: API oficial. Só vê a **própria conta**; a conta do dono tem 0 produtos e 0 vendas. Tem também `_collect_public` (marketplace público, **não oficial**, desligado por padrão).
  - `tiktok_cc.py`: TikTok Creative Center (não oficial).
  - `google_trends.py`: Google Trends e Exploding Topics.
- `escritorio/agentes_reais/minerador_real.py`: método `_init_collectors`, onde os coletores são ligados.
- `escritorio/agentes_reais/tendencias_real.py`: cruza anúncios com o Trends.
- `escritorio/orquestrador/pipeline_auto.py`
  - `PipelineAutomatico.executar_rodada()` hoje gera **candidatos simulados**.
  - `aviso_fonte(settings)` diz ao dono por que a oferta é simulada.
  - `veredito_honesto` e `numeros_permitidos` descartam qualquer texto da IA que cite número que não está nos dados.
- `escritorio/config/settings.py`
  - `_secret(valor_json, "NOME_ENV")`: segredos vêm **da variável de ambiente**.
  - Já existem os campos `serpapi_key` (`SERPAPI_KEY`) e `coletores_publicos_habilitados`.
- `escritorio/config/logging_config.py`
  - `FormatterSemSegredos` e `mascarar_segredos()` apagam tokens antes de gravar no log.
  - httpx/httpcore ficam em WARNING para não registrar URLs.
- Testes de referência:
  - `escritorio/testes/test_hotmart.py` e `test_meta_segredos.py`: padrão `httpx.MockTransport`, sem rede.
  - `conftest.py`.
- Estado atual: `python -m pytest -q` mostra **295 passed**; `python -m escritorio.app --self-test` mostra `self-test: OK`; o ruff só aponta 3 F841 antigos em `test_fase0.py`.

## Regras que não podem ser quebradas

1. **Segredos só por variável de ambiente** (`setx NOME "valor"`).
   - Nunca imprima, logue, salve no banco, coloque em print de tela ou em mensagem de erro.
   - Todo segredo novo precisa ter um padrão em `mascarar_segredos` e um teste provando que ele não aparece no log.
   - **Não** toque nem exiba as chaves que já estão em `config/settings.json`.
2. **Testes nunca usam a rede.** Use sempre `httpx.MockTransport`, com respostas copiadas do formato real (sem dados pessoais).
3. **Não invente API.**
   - Antes de escrever um coletor, leia a documentação oficial atual do serviço e cite a URL no relatório.
   - Faça **uma** chamada real de diagnóstico, por um script fora do projeto que mascara os segredos, e mostre o status e o formato da resposta.
   - Se a chamada falhar, pare e explique. Não "chute" outro formato.
4. **Honestidade de dados.**
   - Oferta real precisa guardar a fonte, a URL de evidência e a data da coleta.
   - Oferta simulada continua marcada `SIMULADA` em todo lugar: painel, toast, Telegram e Discord.
   - Nunca misture as duas no mesmo número.
   - Preço, comissão ou "anúncios ativos" que a fonte não deu ficam **vazios**, nunca estimados como se fossem reais.
5. **Fonte não oficial** (raspagem, robô de terceiro) só roda com `coletores_publicos_habilitados = true`, e o painel precisa avisar "fonte não oficial".
6. **Custo.** Fontes pagas (Apify, SerpApi) precisam de um teto de chamadas por dia, configurável e com padrão baixo, e de um contador visível. Ao chegar no teto, a fonte para e avisa; não cobra a mais.
7. **Um erro numa fonte não derruba as outras nem o escritório.** A mensagem para o dono é curta, em português e diz o que fazer.
8. Nunca diga que algo está "pronto para produção". Não use `--no-verify` nem pule testes.

## Fases (pare no fim de cada uma e espere eu dizer "Sim, próxima")

**G1 — Anúncio real vira oferta real** *(a mais importante: sem ela, fonte nova não aparece no escritório)*
- No `PipelineAutomatico`, use como candidatos os `CollectedAd`/`NicheSignal` reais já salvos pelos coletores. Use os simulados **só** se não houver nenhum real.
- Agrupe por anunciante ou produto, dê score com base na evidência (quantos anúncios ativos, há quantos dias no ar, se a tendência está subindo) e guarde as razões.
- Atualize `aviso_fonte`, o contador e o toast: "Oferta real: X · fonte Y" ou "SIMULADA".

**G2 — Ranking público da Hotmart**
- Verifique se `_collect_public` ainda funciona (teste real). Se o endpoint mudou, corrija pela resposta real ou desligue com aviso.
- Ligue a opção no painel (aba de fontes) com o aviso de fonte não oficial.

**G3 — Biblioteca de Anúncios do Facebook via Apify**
- Novo coletor `coletores/apify_meta.py`, com segredo `APIFY_TOKEN`.
- Escolha um *actor* público e mantido para a Biblioteca de Anúncios. Justifique a escolha (atualização recente, avaliação) e use o endpoint síncrono documentado pelo Apify.
- Entrada: termos de busca e país BR. Saída: anunciante, texto, link da página, data de início, quantidade de anúncios ativos.
- Respeite o teto diário. É fonte não oficial.

**G4 — Central de Transparência de Anúncios do Google via SerpApi**
- Use o `serpapi_key` que já existe. Confirme na documentação da SerpApi o nome exato do motor e dos parâmetros.
- Respeite o teto diário.

**G5 — YouTube Data API v3** (oficial e grátis, com cota)
- Segredo `YOUTUBE_API_KEY`.
- Para cada oferta candidata, busque vídeos de "review", "vale a pena" e "funciona" dos últimos 30 dias.
- Isso vira **sinal de escala** no score, não uma oferta sozinha.
- Controle a cota (uma busca custa 100 unidades, mas confirme na documentação).

**G6 — Painel de fontes**
- Na aba de fontes, cada fonte mostra: ligada ou desligada, oficial ou não, último sucesso, último erro (legível), chamadas de hoje / teto, e um botão "Testar agora".
- Passo a passo com o comando `setx` para copiar (como já existe na aba Mensageiro).

## Entrega de CADA fase

1. Lista de arquivos criados e alterados.
2. Saída **real** de `python -m pytest -q` e de `python -m escritorio.app --self-test`.
3. O resultado da chamada real de diagnóstico, com os segredos mascarados.
4. Prints em `relatorios/prints/`.
5. **O que NÃO foi feito ou verificado**, dito com clareza.
6. Passos para eu testar no PowerShell, um comando por bloco.
