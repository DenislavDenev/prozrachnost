SELECT o.indicator, o.municipality_code, o.bucket, o.sub, o.dataset, o.period_start, o.period_end, o.value, o.weight,
       o.label, o.url, o.note
FROM obshtina.observation o
JOIN core.dataset d ON d.dataset = o.dataset AND d.is_displayable
WHERE o.superseded_at IS NULL
