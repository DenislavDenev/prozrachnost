SELECT s.source, s.dataset, f.last_read_at, f.last_ok_at,
       CASE WHEN f.last_status IN ('loaded', 'confirmed', 'unchanged') THEN 'ok' WHEN f.last_status = 'held' THEN 'held'
            WHEN f.last_status IS NULL THEN 'none' ELSE 'invalid' END,
       (SELECT count(*)::int FROM obshtina.observation o WHERE o.indicator = s.source AND o.superseded_at IS NULL),
       (SELECT max(o.period_end) FROM obshtina.observation o WHERE o.indicator = s.source AND o.superseded_at IS NULL)
FROM ops.source s
LEFT JOIN ops.freshness f ON f.tool = s.tool AND f.source = s.source
WHERE s.tool = 'obshtina'
