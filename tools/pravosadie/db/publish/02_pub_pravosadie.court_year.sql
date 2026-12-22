-- the workload table of the year with the «всичко дела» movement of the same court beside it
SELECT l.court_code, l.year, l.judges, l.received, l.for_review, l.finished, m.within_3m, m.pending_end, l.man_months,
       l.load_received, l.load_review, l.load_finished, l.actual_received, l.actual_review, l.actual_finished
FROM pravosadie.court_load l
LEFT JOIN pravosadie.movement m ON m.year = l.year AND m.court_code = l.court_code AND m.category = 'all' AND m.superseded_at IS NULL
WHERE l.superseded_at IS NULL
