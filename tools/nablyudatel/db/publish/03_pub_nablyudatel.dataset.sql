WITH s AS (SELECT (read_at AT TIME ZONE 'Europe/Sofia')::date AS day FROM nablyudatel.sweep WHERE status <> 'held' ORDER BY sweep_id DESC LIMIT 1)
SELECT d.uri, d.org_id, d.name, d.terms_id, d.version, d.reported, d.created_at, d.updated_at, d.n_resources, d.first_seen_at, d.gone_at,
       u.label, COALESCE(c.updates, 0), c.median_days, c.last_update,
       CASE WHEN d.gone_at IS NOT NULL THEN 'gone' WHEN COALESCE(c.updates, 0) < 4 THEN 'unknown'
            WHEN s.day - c.last_update > 3 * c.median_days THEN 'stopped' WHEN s.day - c.last_update > 1.5 * c.median_days THEN 'late' ELSE 'ok' END
FROM nablyudatel.dataset d CROSS JOIN s
LEFT JOIN nablyudatel.cadence c ON c.dataset_uri = d.uri
LEFT JOIN nablyudatel.used u ON u.dataset_uri = d.uri
