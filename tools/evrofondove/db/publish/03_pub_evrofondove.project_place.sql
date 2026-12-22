SELECT DISTINCT l.programme_id, l.project_id, l.municipality_code FROM evrofondove.project_place l
JOIN evrofondove.project p ON p.programme_id = l.programme_id AND p.project_id = l.project_id
  AND p.superseded_at IS NULL AND p.gone_at IS NULL
WHERE l.municipality_code IS NOT NULL
