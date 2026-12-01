# Mercadez Scraper V5.2

Base: V5.1. Preserva as tabelas auxiliares e os dados de producao. O workflow
publica no mesmo PostgreSQL usado pelo FastAPI; nao altera o backend ou o frontend.

## Fluxo

- Coleta sequencial com 40 itens por pagina, intervalo minimo de 3 segundos e
  limite de offset 999. HTTP 401/403/429 continua interrompendo as consultas.
- Registros, checkpoints e catalogo sao persistidos por pagina.
- A janela de coleta termina 310 minutos apos o inicio do job (inclui instalacao).
  O job tem 330 minutos; a sincronizacao final tem teto de 4 minutos e a
  publicacao de 12 minutos. Um encerramento forcado pode impedir a etapa final;
  a execucao posterior tenta publicar novamente o que ainda for elegivel.
- A publicacao roda mesmo com coleta parcial, inclusive nos horarios de retomada
  sem coleta pendente. Cada filial usa uma transacao propria; falhas SQL sao
  registradas e outras filiais podem continuar. Nao apaga produtos nem altera IDs.
- Uma execucao parcial com progresso e tarefas retomaveis solicita imediatamente
  outro workflow para o mesmo ciclo, ate tres retomadas encadeadas. Horarios
  de contingencia: 02:17, 08:17, 14:17 BRT; novo ciclo diario: 20:17 BRT.
  Nao encadeia quando nao ha progresso, ocorre falha critica ou ha bloqueio.
  O GitHub pode atrasar a fila; nao e um daemon 24h garantido.
- Novas subcategorias somente sao registradas se o JSON retornar identificadores
  explicitos em productSearch.subCategories/subcategories. Nao garante que a
  fonte realmente exponha esses campos. Mantem as 104 candidatas anteriores e
  identifica tarefas LIMIT para auditoria. Nao tenta ultrapassar o offset 999.
- Relatorio por filial e geral com paginas, registros, alteracoes, conflitos,
  imagens e estado das tarefas. Contadores globais de produtos sao do staging,
  nao representam necessariamente novos produtos nesta execucao.

## Politica de publicacao

O workflow usa PUBLICATION_POLICY=session por padrao, seguindo a associacao
provisoria aceita na integracao manual anterior. Uma selecao aceita pelo servidor
na mesma sessao nao prova independentemente a identidade da filial. O modo
session permite publicar observacoes novas associadas a essa sessao, sem criar
provas falsas. O modo verified aceita apenas provas explicitas do catalogo.
Para exigir essa segunda politica, configure a variavel PUBLICATION_POLICY=verified
em Settings / Secrets and variables / Actions. Se a fonte nao retornar provas,
nenhum preco sera publicado nesse modo.

A publicacao usa os nomes exatos das 15 lojas cadastradas, SKU e catalogo auxiliar,
correspondencia unica de nome na filial para vincular a producao legada, preco
positivo, disponibilidade verdadeira, data de consulta de ate 24h, e preserva
precos mais recentes. Conflitos, nomes ambiguos e identidades canonicas ambiguas
ficam de fora. A tabela scraper_v52_publication registra o ultimo vinculo e
observacao publicada, com SESSION ou VERIFIED. Nao representa prova independente
para registros SESSION. Dados antigos sem prova/sessao V5.2 permanecem em staging;
nao sao promovidos retroativamente. O preco muda apenas se for diferente e o
historico e gravado na mesma transacao. Preenche imagens ausentes sem substituir
imagens existentes.

## Instalacao

1. Substitua os arquivos do repositorio, mantendo o Secret DATABASE_URL existente.
2. Use o mesmo banco de producao do FastAPI. As tres novas tabelas auxiliares sao
   criadas automaticamente pelo comando init. O usuario precisa de permissao DDL
   nas auxiliares e DML nas tabelas de producao. Use conexao direta do Neon para
   o bloqueio advisory de sessao; nao use pooler em modo transaction.
3. O workflow precisa de Actions: write para encadear via GITHUB_TOKEN. Se a
   organizacao bloquear essa permissao, permanecem os horarios programados.
4. Para retomar o ciclo anterior, execute workflow manual com cycle=2026-12-01,
   resume_only=true e hop=0. Para nova coleta, deixe cycle vazio e resume_only=false.
5. Para simular a publicacao (sem escrita em producao):
   python main.py publish --mode web --policy session
   Para aplicar manualmente: acrescente --apply. O workflow ja usa --apply.

## Validacao

Testes locais SQLite e sintaxe Python/YAML; publicacao SQL PostgreSQL e GitHub
Actions nao foram executados contra os servicos reais. Nao ha garantia de
cobertura integral ou de identidade das observacoes SESSION. Verifique o primeiro
relatorio de publicacao e os precos na API antes de confiar na atualizacao.
