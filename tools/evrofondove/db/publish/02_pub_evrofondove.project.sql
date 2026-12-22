SELECT p.programme_id, p.project_id, p.name,
  CASE WHEN e.kind = 'person' THEN NULL ELSE p.description END,
  p.fund, p.status, p.start_date, p.end_date, p.months, p.total_eur,
  (SELECT sum(a) FROM unnest(p.paid_parts) a), p.own_eur, e.kind, e.eik, e.name, array_to_string(p.places, '; ')
FROM evrofondove.project p
JOIN evrofondove.entity e ON e.programme_id = p.programme_id AND e.entity_id = p.beneficiary_entity_id AND e.superseded_at IS NULL
WHERE p.superseded_at IS NULL AND p.gone_at IS NULL
