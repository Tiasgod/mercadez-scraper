-- Somente leitura. Executar no SQL Editor do Neon.
BEGIN TRANSACTION READ ONLY;
SELECT l.id,l.nome,COUNT(p.id) AS registros,COUNT(DISTINCT lower(trim(p.nome_produto))) AS nomes_distintos
FROM lojas_externas l LEFT JOIN produtos p ON p.loja_externa_id=l.id
GROUP BY l.id,l.nome ORDER BY registros DESC;
SELECT loja_externa_id,lower(trim(nome_produto)) AS nome,COUNT(*) AS registros
FROM produtos WHERE loja_externa_id IS NOT NULL GROUP BY 1,2 HAVING COUNT(*)>1 ORDER BY registros DESC LIMIT 100;
SELECT table_name,column_name,data_type FROM information_schema.columns
WHERE table_schema='public' AND table_name IN ('produtos','lojas_externas','historico_precos') ORDER BY table_name,ordinal_position;
ROLLBACK;
