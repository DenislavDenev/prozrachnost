SELECT p.programme_id, p.project_id, u.n::int, e.kind, e.eik, e.name
FROM evrofondove.project p CROSS JOIN LATERAL unnest(p.partner_ids) WITH ORDINALITY u(entity_id, n)
JOIN evrofondove.entity e ON e.programme_id = p.programme_id AND e.entity_id = u.entity_id AND e.superseded_at IS NULL
WHERE p.superseded_at IS NULL AND p.gone_at IS NULL
