SELECT c.programme_id, c.contract_id, c.occurrence, c.project_id, c.signed_on, c.amount_eur,
  CASE WHEN e.kind = 'person' THEN NULL ELSE c.description END, e.kind, e.eik, e.name
FROM evrofondove.contract c
JOIN evrofondove.entity e ON e.programme_id = c.programme_id AND e.entity_id = c.entity_id AND e.superseded_at IS NULL
WHERE c.superseded_at IS NULL AND c.gone_at IS NULL
