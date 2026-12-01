-- Somente leitura; executar após inicialização da V4.2.
SELECT s.store, s.store_id, s.expected_name,
       COUNT(p.sku) AS skus_associados,
       COUNT(p.product_id) AS produtos_vinculados,
       COUNT(*) FILTER (WHERE p.published_at >= now() - interval '24 hours') AS publicados_24h
FROM scraper_v42_store_map s
LEFT JOIN scraper_v42_product_map p ON p.source=s.source AND p.store=s.store
GROUP BY s.store,s.store_id,s.expected_name ORDER BY s.store;

-- Amostra de SKUs sem vínculo: candidatos, NÃO correspondências confirmadas.
SELECT p.store,p.sku,p.name,p.price,p.checked_at
FROM scraper_v4_prices p
LEFT JOIN scraper_v42_product_map m ON m.source=p.source AND m.store=p.store AND m.sku=p.sku
WHERE p.source='nagumo' AND m.sku IS NULL
ORDER BY p.store,p.sku LIMIT 100;
