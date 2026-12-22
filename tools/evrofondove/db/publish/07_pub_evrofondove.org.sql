-- built from the serving tables filled above, so the rankings are of exactly what the pages show
WITH b AS (SELECT eik, count(*)::int n, sum(total_eur) total, sum(paid_eur) paid FROM pub_evrofondove.project WHERE eik IS NOT NULL GROUP BY eik),
     c AS (SELECT eik, count(*)::int n, sum(amount_eur) total FROM pub_evrofondove.contract WHERE eik IS NOT NULL GROUP BY eik),
     s AS (SELECT eik, count(*)::int n FROM pub_evrofondove.contract_sub WHERE eik IS NOT NULL GROUP BY eik),
     names AS (SELECT eik, mode() WITHIN GROUP (ORDER BY name) AS name FROM evrofondove.entity
               WHERE superseded_at IS NULL AND eik IS NOT NULL GROUP BY eik)
SELECT names.eik, names.name, b.n, b.total, b.paid, c.n, c.total, s.n
FROM names LEFT JOIN b USING (eik) LEFT JOIN c USING (eik) LEFT JOIN s USING (eik)
WHERE b.n IS NOT NULL OR c.n IS NOT NULL OR s.n IS NOT NULL
