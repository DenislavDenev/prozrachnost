SELECT g.programme_id, g.name, g.period_name,
  (SELECT count(*) FROM evrofondove.project p WHERE p.programme_id = g.programme_id AND p.superseded_at IS NULL AND gone_at IS NULL)::int,
  (SELECT count(*) FROM evrofondove.contract c WHERE c.programme_id = g.programme_id AND c.superseded_at IS NULL AND c.gone_at IS NULL)::int,
  (SELECT sum(total_eur) FROM evrofondove.project p WHERE p.programme_id = g.programme_id AND p.superseded_at IS NULL AND p.gone_at IS NULL),
  (SELECT sum(a) FROM evrofondove.project p, unnest(p.paid_parts) a WHERE p.programme_id = g.programme_id AND p.superseded_at IS NULL AND p.gone_at IS NULL),
  g.source_projects, g.source_total_eur, g.source_paid_eur,
  g.diff_projects, g.diff_total_eur, g.diff_paid_eur, g.read_at
FROM evrofondove.programme g WHERE g.read_at IS NOT NULL AND g.gone_at IS NULL
