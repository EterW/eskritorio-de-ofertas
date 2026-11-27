# Os 3 repositórios no Escritório de Ofertas: o que entra e o que fica de fora

Os três têm licença **MIT**: pode usar e adaptar, desde que mantenha o crédito. No opensquad, a licença está escrita no README e no `package.json`, mas o repositório não tem o arquivo LICENSE. Todo conteúdo adaptado vai levar um cabeçalho com a origem.

| Repositório | Autor | O que é |
|---|---|---|
| [renatoasse/opensquad](https://github.com/renatoasse/opensquad) | Renato Asse | "Squads" de agentes em pipeline, com checkpoints de aprovação humana, guias de boas práticas por formato e um escritório virtual 2D |
| [msitarzewski/agency-agents](https://github.com/msitarzewski/agency-agents) | Mike Sitarzewski | Cerca de 200 "funcionários" especialistas, cada um com personalidade, processo e entregas |
| [gooseworks-ai/goose-skills](https://github.com/gooseworks-ai/goose-skills) | GooseWorks | 181 skills de marketing e anúncios, organizadas em playbooks |

## O que ENTRA (porque agrega a um escritório de ofertas)

### opensquad → como o trabalho é organizado
- **Squad com checkpoints:** uma equipe em sequência (Pesquisador → Estrategista → Redator → Revisor) que **pausa e pede sua aprovação** antes de seguir. Combina com a fila de aprovação do Diretor, que já existe.
- **Arquiteto:** você descreve o que precisa em português e ele monta o squad (quem participa, em que ordem e onde para para aprovar).
- **Guias de boas práticas** para copywriting, pesquisa, revisão, e-mail de vendas, Reels, Stories, YouTube Shorts e WhatsApp. Viram o "manual" de cada agente.
- **Radar de tendências** alimentando outros squads.

### agency-agents → quem trabalha no escritório (catálogo para contratar)
- **Mídia paga:** creative strategist, paid social, PPC, auditor, tracking.
- **Marketing:** TikTok strategist, growth hacker, content creator, Instagram curator, e-mail strategist, carousel engine, livestream commerce, cross-border e-commerce.
- **Vendas:** offer/lead-gen strategist, pipeline analyst, proposal strategist.
- **Produto e testes:** trend researcher, feedback synthesizer, **reality checker** (combina com o filtro anti-invenção que já existe), evidence collector.
- **Gestão:** project shepherd, studio producer, experiment tracker, chief of staff, pricing analyst, CFO, organizational psychologist (útil para o RH: conflitos e esgotamento).
- A ideia de **personalidade** de cada agente, usada nas conversas e discussões no escritório.

### goose-skills → como cada tarefa é feita (procedimentos)
- **claims-gate** e **ad-policy-check / meta-ad-policy-checker:** barram promessa sem prova e anúncio que violaria as regras da Meta e do TikTok.
- **ad-angle-miner:** ângulos de anúncio apoiados em fatos do produto e na linguagem do cliente.
- **competitor-ad-intelligence:** padrões criativos de concorrentes nas bibliotecas de anúncios. Depende de uma fonte de dados (Apify).
- **plan-campaign:** plano de campanha com orçamento, testes e canais.
- **analyze-performance:** leitura semanal do que funcionou. Combina com o relatório semanal no Telegram.
- **email-lifecycle-offer-math:** cálculo de desconto e frete contra a margem. Combina com a calculadora de margem do TikTok Shop.
- **honest-review** e **comment-mining** (linguagem real dos clientes nos comentários).

## O que fica DE FORA (e por quê)

| Item | Motivo |
|---|---|
| Agentes de engenharia, games, GIS, saúde, jurídico, acadêmico, governo e plataformas chinesas (Douyin, Weibo, Xiaohongshu…) | Não têm relação com garimpar e validar ofertas |
| Skills de vídeo do goose-skills (cerca de 60 renderizadores, FAL, ElevenLabs, Seedance) | Exigem o proxy pago da GooseWorks e chaves de geração de mídia; o Ollama local não gera vídeo nem imagem |
| Instalador do gooseworks (MCP, login Google) e comandos `/opensquad` de IDE | Foram feitos para rodar dentro de IDEs (Claude Code, Cursor). O escritório é um app próprio em Python: os procedimentos são reescritos para rodar nele |
| Publicação automática (Instagram, Blotato, Resend) | Postar ou enviar em seu nome exige sua conta e aprovação; pode entrar depois, com checkpoint |
| Navegação com login salvo (Sherlock / Playwright do opensquad) | Guarda cookies das suas contas; risco de privacidade |

## Fases de implementação (uma por vez, parando para você aprovar)

| Fase | O que muda | Origem |
|---|---|---|
| **I1 ✔** | Agentes andam muito menos; a rodada de oferta leva de 3 a 8 min (antes, 30 a 60 min) | pedido seu |
| **I2 ✔** | Escritório vivo: plantas, máquina de café, bebedouro, quadro branco, estantes, impressora, sofá, janelas, relógio, tapetes; animações sentado (digitando, tomando café, ao telefone) | pedido seu |
| **I3 ✔** | Interface profissional: barra superior padrão, painel lateral reorganizado, botões nos lugares de costume, status da IA mais claro e bonito | pedido seu |
| **I4 ✔** | RH inteligente: contratar do catálogo quando a demanda sobe; discussões e brigas; demissão por ociosidade ou esgotamento; mesas que aparecem e somem | agency-agents |
| **I5 ✔** | Squads com checkpoints, Arquiteto e boas práticas | opensquad |
| **I6 ✔** | Procedimentos de marketing: claims-gate, política de anúncios, ângulos, plano de campanha, leitura semanal, cálculo de margem | goose-skills |

## O que ficou pronto em cada fase

- **I1:** rodada de oferta em 3–8 min; agentes andam bem menos.
- **I2:** copa, bebedouro, estantes, impressora, sofá, relógio, cartaz e janelas por hora do dia; pausas com café/telefone.
- **I3:** barra de ferramentas no topo com ícones, Ajuda (F1), abas com ícones, IA "pensando", aba IA redesenhada.
- **I4:** RH com 21 vagas do agency-agents: contrata com fila alta, demissão por esgotamento ou falta de trabalho, discussões e brigas; /rh, /contratar, /demitir.
- **I5:** squads do opensquad: Arquiteto, etapas com agentes reais, checkpoints Aprovar/Refazer/Parar, manuais de boas práticas, trava de números; /squad.
- **I6:** procedimentos do goose-skills sem IA: /checar (promessas e política), /margem, /campanha (a meta cabe?), /semanal (escalar, pausar, esperar); squad "Plano de campanha"; revisões e contas dos squads usam esses procedimentos.
