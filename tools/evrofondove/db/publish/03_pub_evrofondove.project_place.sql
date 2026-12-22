SELECT l.programme_id, l.project_id, l.n, l.oblast_code, l.municipality_code FROM evrofondove.project_place l
JOIN evrofondove.project p ON p.programme_id = l.programme_id AND p.project_id = l.project_id
  AND p.superseded_at IS NULL AND p.gone_at IS NULL
WHERE l.oblast_code IS NOT NULL
