## Agente Social Media (Fuzenix + Órbita/Eduzz)
- Especificação completa em docs/agente_social_media.md. Leia antes de qualquer trabalho nesse agente.
- Windows. Python do projeto: .venv\Scripts\python. Testes: .venv\Scripts\python -m pytest
- Tudo local (Ollama), zero telemetria, sem chamadas de rede novas. Sem dependência nova sem avisar.
- Nunca leia, imprima nem altere .env* ou segredos. Nunca faça commit.
- Siga os padrões dos agentes existentes; não invente nomes de pastas ou funções, confira no código.
- TDD: teste que falha primeiro, depois o código.
- Faça só o passo pedido. Ao terminar, rode os testes e responda em até 8 linhas: arquivos criados/alterados, resultado dos testes, pendências.
- Nenhuma publicação real durante o desenvolvimento: só dry-run e conectores falsos (mock).

## Análise de ofertas (NSI)
- Especificação em docs/agente_nsi_ofertas.md. Leia antes de trabalhar nesse agente.
- Todo número do relatório tem etiqueta (medido/estimado/informado/indisponível). Não inventar número.
- Criativos sempre originais; referências de terceiros só como estudo privado.
- O coletor recusa endereços internos.
- Núcleo pronto (sem UI): parser `NSI <url> [obs]`, fetcher, COLETOR, ESTIMADOR, ORÇAMENTO, VEREDITO, RELATÓRIO.
- Módulos: `escritorio/ia/nsi_comando.py`, `nsi_fetcher.py`, `nsi_schema.py`; `escritorio/orquestrador/nsi_coletor.py`, `nsi_estimador.py`, `nsi_veredito.py`, `nsi_pipeline.py`, `nsi_relatorio.py`.
- Premissas editáveis em `config/estimativas.yaml` (margem, tráfego, orçamento, pesos do veredito, corte de risco).
- Relatório em `settings.reports_dir / "ofertas"`: `<dominio>_<data>.md` e `.json`.
- Rodar pelo chat do orquestrador: `NSI <url> [obs]`. Nível: `NSI 1|2|3 <url>` (padrão 3).
- O pipeline roda em thread própria; progresso por evento `nsi_progresso`; cancela com `cancelar_nsi()`.
- Testes: `escritorio/testes/test_nsi_*.py`. Os de rede real só rodam com `APEX_TESTES_NSI_LIVE=1`.

## Interface do Escritório
- Especificação em docs/interface_escritorio.md. Diagnóstico em docs/diagnostico_ui.md.
- Camadas separadas, tipos, sem TODO nem placeholder, sem exceção solta no loop principal.
- Trabalho longo sempre em thread; a interface nunca congela. Toda ação é botão, menu, campo ou atalho.
- Confira a API real de pygame-ce e pygame_gui instalados antes de usar.
- Testes de interface sem tela e capturas para conferir o visual.

## Radar de Reclamações
- Especificação em docs/radar_reclamacoes.md.
- Navega sozinho no Reclame Aqui, só em páginas públicas de empresa; nunca /busca/. Ritmo de 1 requisição a cada 3 segundos e robots.txt respeitado.
- Se for bloqueado, cai para o modo assistido sem tentar contornar.
- Nunca guardar dado pessoal de consumidor; usar o sanitizador existente.
- Distribui resultados aos outros agentes pelo orquestrador, cada um recebendo só o que precisa.
