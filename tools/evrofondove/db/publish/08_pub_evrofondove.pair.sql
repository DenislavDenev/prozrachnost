SELECT p.eik, c.eik, count(*)::int, sum(c.amount_eur)
FROM pub_evrofondove.contract c
JOIN pub_evrofondove.project p ON p.programme_id = c.programme_id AND p.project_id = c.project_id
WHERE p.eik IS NOT NULL AND c.eik IS NOT NULL AND p.eik <> c.eik
GROUP BY p.eik, c.eik
