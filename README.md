# V5.2 — Atualizacao automatica

Consulte [README_V52.md](README_V52.md) para instalacao, continuidade e politica de publicacao. O restante deste README documenta as versoes anteriores.

# Mercadez Scraper V5.1

Coleta incremental do catalogo Nagumo para PostgreSQL (Neon), com GitHub Actions, catalogo central por GTIN/SKU e precos por filial. A V5.1 preserva as tabelas auxiliares V4/V5 e acrescenta continuidade, controle de tempo, evidencia de filial, relatorios e reducao de escritas.

## Executar no GitHub Actions

1. Configure `DATABASE_URL` como Secret do repositorio, apontando para o Neon.
2. Envie os arquivos para a branch `main`.
3. Em Actions, selecione **Mercadez - Coleta Nagumo**, clique em Run workflow e deixe os campos vazios para a coleta de todas as filiais.

O modo web nao exige login, token ou `SOURCE_APPROVED` interno. O arquivo `data/nagumo_config.json` e opcional como configuracao operacional; o planejamento utiliza os codigos e departamentos legados. O workflow mantem `PUBLICATION_APPROVED=false`. O modo API e um adaptador separado para um eventual feed HTTPS contratado, nao uma API oficial confirmada.

## Horarios e continuidade

- 20h17 BRT: inicia o ciclo diario completo (23h17 UTC).
- 02h17, 08h17 e 14h17 BRT: tentam retomar o ciclo elegivel mais antigo entre os dois ciclos diarios anteriores. Sem pendencias elegiveis, nenhuma consulta ao Nagumo e feita.
- Cada job possui timeout de 330 minutos. O prazo cooperativo e de 315 minutos desde a primeira etapa; o restante e reservado para finalizar, sincronizar e relatar. Um timeout externo com margem de 90 segundos e encerramento forcado apos 30 segundos e uma protecao adicional. Encerramentos abruptos podem impedir etapas finais; paginas ja confirmadas permanecem gravadas.
- O plano inteiro e registrado como tarefas antes da coleta. A retomada prioriza tarefas ainda nao iniciadas, depois as pausadas e falhas elegiveis. Tarefas DONE, LIMIT e INVALID nao sao repetidas automaticamente dentro do mesmo ciclo. Erros de paginacao antigos no offset limite sao convertidos em LIMIT.
- Os horarios sao aproximados, sujeitos ao agendamento do GitHub. O workflow tem concorrencia serial e a coleta usa lock no PostgreSQL. Nao ha promessa de que todo o catalogo cabera em um dia. Ciclos mais antigos permanecem no banco e podem ser retomados manualmente; a retomada agendada possui janela limitada para evitar acumulo ilimitado de ciclos antigos.
- Para retomar manualmente um ciclo, informe a mesma data no campo `cycle`. Uma execucao normal pode acrescentar tarefas ao plano; a retomada agendada somente trabalha com tarefas ja registradas. Mudancas de identificadores/categorias podem deixar tarefas antigas fora do plano atual; elas permanecem visiveis no relatorio.

## Coleta e cobertura

15 filiais, 13 departamentos e 104 caminhos candidatos de subcategorias (117 tarefas por filial, 1755 no total com configuracao padrao). Os identificadores candidatos nao foram validados contra o catalogo ao vivo. A coleta usa paginas de ate 40, offset maximo 999 e intervalo minimo de 3 segundos. A expansao por subcategorias nao altera o limite por consulta; departamentos principais permanecem como complemento. Para desativar a expansao, use `use_subcategories: false` em `data/nagumo_config.json`.

HTTP 500/502/503/504 e falhas de transporte recebem ate tres tentativas. HTTP 401/403/429 interrompe a fonte e grava um bloqueio persistente. A retomada automatica nao limpa esse bloqueio. Apos resolver e revisar a causa, o comando `python main.py unblock --mode web --confirm-reviewed` esta disponivel; nao utilize para contornar uma recusa do servidor.

## Banco e otimizacao

As paginas e os checkpoints sao gravados na mesma transacao. Nenhuma tabela ou registro anterior e apagado. As tabelas auxiliares existentes sao reutilizadas; `scraper_v51_price_evidence` e o indice `ix_scraper_v51_prices_source_sku` sao criados automaticamente. O indice melhora buscas por SKU e consolidacao. O usuario do banco precisa ter permissao para criar tabela e indice.

- `scraper_v4_prices`: observacao por fonte, filial e SKU.
- `scraper_v4_history`: historico de mudancas de preco.
- `scraper_v4_tasks`: cursor, estado e progresso por ciclo, filial e categoria.
- `scraper_v4_blocks`: circuit breaker persistente.
- `scraper_v5_catalog` e `scraper_v5_aliases`: catalogo central por GTIN valido ou SKU da fonte, com reaproveitamento de imagens.
- `scraper_v51_price_evidence`: evidencia da filial vinculada ao timestamp da observacao; evidencia antiga nao autoriza publicar um preco novo.

As leituras sao restritas aos SKUs do lote, com joins para reduzir consultas. Uma observacao identica e recente (menos de seis horas) nao gera nova escrita, salvo mudanca no estado da evidencia. Precos e demais campos alterados sao gravados imediatamente. O historico recebe somente mudancas de preco. O catalogo preserva imagens ja cadastradas; GTIN divergente e registrado como conflito e o preco anterior e preservado. A sincronizacao de dados anteriores procura aliases e imagens faltantes e nao transfere todos os registros a cada execucao. A sincronizacao inicial e a final trabalham em lotes; se o tempo acabar, os lotes confirmados permanecem no banco.

Ainda e necessario consultar a fonte para descobrir mudancas de preco, pois nao existe feed delta confirmado. O timestamp `checked_at` de observacoes identicas pode ficar defasado em ate seis horas em relacao a uma nova consulta; ele representa a ultima observacao persistida, nao cada acesso HTTP.

## Validacao das filiais e publicacao

Cada filial utiliza contexto Playwright separado. Selecionar uma loja com HTTP 200 e `success=true` nao prova sozinho a identidade do catalogo. O validador utiliza apenas identificadores explicitamente retornados em `storeId` ou `productSearch.storeId`, nunca um ID copiado da requisicao. Divergencias interrompem a coleta; ausencia de evidencia nao impede staging, mas impede publicacao. Os dados antigos continuam sem comprovacao ate haver nova observacao com evidencia.

O bridge manual V4.2 continua disponivel, agora exige tambem evidencia correspondente ao timestamp da observacao. A sincronizacao automatica e do catalogo auxiliar, nao de `produtos` ou `historico_precos` do backend. Para publicar, e necessario revisar os vinculos de filiais e produtos no bridge existente, alem da evidencia de origem e demais regras de elegibilidade. O workflow nao ativa publicacao em producao. Os campos observados ate agora podem nao incluir identidade de filial; nao se promete comprovacao independente de todas as filiais sem examinar respostas reais. A integracao usa o contrato observado e nao inventa estoque ou IDs. Disponibilidade ausente continua conservadoramente indisponivel, conforme parser V5.

## Relatorios e estados

O resumo do GitHub Actions inclui JSON e codigo de saida. `products`, `canonical_products`, `history`, `verified_observations` e `unverified_observations` sao contagens da fonte nas tabelas auxiliares (nao apenas novos dados do ciclo). `pages`, `tasks`, `requested_stores`, `requested_tasks` e `task_completion_pct` se referem ao ciclo. A porcentagem e de tarefas finalizadas, nao de todos os produtos existentes.

| Estado | Significado |
|---|---|
| PENDING | Ainda nao iniciada |
| RUNNING | Pagina persistida, mais paginas pendentes |
| PAUSED | Prazo de coleta encerrado, pode retomar |
| DONE | Paginacao chegou ao fim observado |
| LIMIT | Limite local atingido, exige outra estrategia de cobertura |
| PARTIAL | Falha recuperavel apos paginas gravadas |
| FAILED | Falha recuperavel antes de gravar paginas |
| INVALID | Resposta/categoria invalida, sem repeticao automatica |
| CRITICAL | Erro estrutural ou inesperado, execucao interrompida |
| BLOCKED | Recusa HTTP, fonte suspensa |

Saida do CLI: 0 para coleta completa; 2 para parcial (workflow emite aviso e preserva dados); 1 para critica. Falhas externas do processo ou da infraestrutura podem retornar outros codigos. O relatorio distingue os estados das tarefas, e o resumo inclui o codigo do processo para identificar falhas externas.

## Comandos locais opcionais

```powershell
python -m pip install -r requirements.txt
python -m playwright install chromium
python main.py init --mode web
python main.py run --mode web --stores 22
python main.py run --mode web --cycle 2026-11-30 --resume-only
python main.py sync --mode web
python main.py report --mode web --cycle 2026-11-30
```

Configure `DATABASE_URL` no ambiente ou arquivo `.env` local (nao enviar ao GitHub). O modo demo e destinado a SQLite. O workflow real nao executa testes. A suite local usa SQLite e respostas simuladas, nao consulta a vitrine nem o Neon de producao.

## Limites de verificacao

Esta versao foi verificada localmente, sem executar contra a fonte real ou alterar remotamente GitHub/Neon. A cobertura completa e a identidade real das filiais dependem do catalogo retornado. O agendamento de retomadas aumenta o consumo potencial de minutos do GitHub; as consultas continuam sequenciais e com os limites existentes.
