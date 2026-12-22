SELECT c.programme_id, c.contract_id, c.occurrence, u.n::int, e.kind, e.eik, e.name
FROM evrofondove.contract c CROSS JOIN LATERAL unnest(c.sub_ids) WITH ORDINALITY u(entity_id, n)
JOIN evrofondove.entity e ON e.programme_id = c.programme_id AND e.entity_id = u.entity_id AND e.superseded_at IS NULL
WHERE c.superseded_at IS NULL AND c.gone_at IS NULL
