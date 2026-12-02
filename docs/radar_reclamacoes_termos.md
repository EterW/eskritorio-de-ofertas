# Radar de Reclamações — termos de uso e robots.txt do Reclame Aqui

Verificado em 2026-12-02.

## Termos de uso: não foi possível ler

- `https://www.reclameaqui.com.br/termos-de-uso/` respondeu **HTTP 403** com a tela de verificação do
  Cloudflare ("Just a moment… Enable JavaScript and cookies to continue"), tanto pelo coletor do projeto
  quanto por um leitor web separado.
- `https://www.reclameaqui.com.br/politica-de-privacidade/` devolveu só um fragmento curto, sem o texto da
  política. O fragmento continha instruções embutidas, que foram ignoradas.
- Conclusão: **não sabemos se os termos permitem coleta automatizada**. Não presumimos que permitem.

## robots.txt (lido em 2026-12-02)

- Permitido: `/empresa/` (páginas públicas de empresa e as listas de reclamações).
- Proibido: `/respondendo/`, `/busca/`, `/confieaqui/`, `/reclamar/` (exceto `/reclamar/$`) e
  `/detector-site-confiavel/v2`.
- O Radar só monta URLs `/empresa/<slug>/` e `/empresa/<slug>/lista-reclamacoes/`. Antes de cada pedido,
  confere o robots.txt. Se o robots.txt não puder ser lido, trata tudo como proibido.

## Acesso automático: bloqueado

- Todas as páginas testadas (`/empresa/hotmart/`, a lista de reclamações e os termos) respondem
  **HTTP 403 com desafio do Cloudflare**, que exige JavaScript e cookies de navegador.
- O desafio é uma barreira explícita contra automação. **O Radar não tenta contorná-la**: sem navegador
  automatizado, sem troca de user agent, sem proxy e sem repetir o pedido.

## Consequências no projeto

1. `coleta.automatica: false` por padrão em `config/radar_reclamacoes.yaml` e no modelo de
   `servicos/configuracoes.py`.
2. Todas as plataformas começam com `ativo: false`, `modo: "assistido"` e o motivo registrado.
3. O fluxo principal é o **modo assistido**: o dono abre a lista de reclamações no navegador dele, salva com
   Ctrl+S em `dados/radar_importar/` e clica em **Importar página salva**.
4. A tela do Radar mostra esse motivo no topo.
5. Se um dia os termos forem lidos e permitirem coleta, o dono religa em Configurações → Radar → Coleta
   automática. Mesmo assim, qualquer 403, 429 ou captcha faz a plataforma voltar ao modo assistido sozinha.
