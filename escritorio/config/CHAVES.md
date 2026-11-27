# Documentação das Chaves de API

Este arquivo documenta as chaves de API usadas pelo Escritório de Ofertas. As chaves podem ser definidas de duas formas (ordem de precedência):

1. **Variáveis de ambiente** (recomendado para produção)
2. **Arquivo `settings.json`** (válido para desenvolvimento)

## Variáveis de Ambiente

| Variável | Descrição | Obrigatória |
|----------|-----------|-------------|
| `META_ACCESS_TOKEN` | Token long-lived (60 dias) do Facebook Graph API com permissão `ads_read` | Não |
| `HOTMART_CLIENT_ID` | Client ID do app Hotmart (OAuth2 Client Credentials) | Não |
| `HOTMART_CLIENT_SECRET` | Client Secret do app Hotmart | Não |
| `SERPAPI_KEY` | Chave da SerpAPI para Google Trends (100 req/mês grátis) | Não |
| `ESCRITORIO_DATA_DIR` | Diretório de dados (padrão: `./dados`) | Não |
| `ESCRITORIO_REPORTS_DIR` | Diretório de relatórios (padrão: `./relatorios`) | Não |
| `ESCRITORIO_ASSETS_DIR` | Diretório de assets (padrão: `./assets`) | Não |

## Como Obter as Chaves

### Meta Ads Library (Graph API)
1. Acesse https://developers.facebook.com/apps/
2. Crie um app do tipo "Business"
3. Adicione o produto "Marketing API"
4. Gere um token de acesso com permissão `ads_read`
5. Use o **Access Token Debugger** para estender para 60 dias (long-lived)
6. Defina `META_ACCESS_TOKEN` ou adicione ao `settings.json`

### Hotmart API
1. Acesse https://developers.hotmart.com/
2. Crie um novo aplicativo
3. Configure OAuth2 Client Credentials
4. Scopes necessários: `read_products`, `read_sales`
5. Defina `HOTMART_CLIENT_ID` e `HOTMART_CLIENT_SECRET`

### SerpAPI (Google Trends)
1. Acesse https://serpapi.com/
2. Crie conta (100 requests/mês grátis)
3. Pegue a API Key em Account → API Key
4. Defina `SERPAPI_KEY`

## Configurações Adicionais no `settings.json`

```json
{
  "meta_graph_version": "v20.0",
  "coletores_publicos_habilitados": false,
  "coleta_intervalo_min": 30,
  "coleta_intervalo_max": 60
}
```

- `coletores_publicos_habilitados`: Habilita coletores que usam endpoints não-oficiais/raspagem (TikTok Creative Center, Hotmart Marketplace público, Google Trends sem SerpAPI). **Padrão: false**.
- `coleta_intervalo_min` / `coleta_intervalo_max`: Intervalo em minutos entre ciclos de coleta do Minerador Real (aleatório entre min e max).

## Segurança

- **NUNCA** commite chaves reais no repositório
- Use variáveis de ambiente em produção
- O método `Settings.redacted()` mascara segredos nos logs (mostra apenas últimos 4 caracteres)