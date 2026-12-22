WITH s AS (SELECT (read_at AT TIME ZONE 'Europe/Sofia')::date AS day FROM nablyudatel.sweep WHERE status <> 'held' ORDER BY sweep_id DESC LIMIT 1),
d AS (
  SELECT d.org_id, d.gone_at, COALESCE(c.updates, 0) AS updates, c.median_days, c.last_update
  FROM nablyudatel.dataset d LEFT JOIN nablyudatel.cadence c ON c.dataset_uri = d.uri
), st AS (
  SELECT d.org_id, CASE WHEN d.gone_at IS NOT NULL THEN 'gone' WHEN d.updates < 4 THEN 'unknown'
      WHEN s.day - d.last_update > 3 * d.median_days THEN 'stopped' WHEN s.day - d.last_update > 1.5 * d.median_days THEN 'late' ELSE 'ok' END AS status
  FROM d CROSS JOIN s
)
SELECT o.org_id, o.name, count(st.status) FILTER (WHERE st.status <> 'gone')::int, count(*) FILTER (WHERE st.status = 'ok')::int,
       count(*) FILTER (WHERE st.status = 'late')::int, count(*) FILTER (WHERE st.status = 'stopped')::int,
       count(*) FILTER (WHERE st.status = 'unknown')::int, count(*) FILTER (WHERE st.status = 'gone')::int
FROM nablyudatel.org o LEFT JOIN st ON st.org_id = o.org_id GROUP BY o.org_id, o.name
