SELECT court_code, year, category, pending_start, received, total, finished, within_3m, pending_end, consistent
FROM pravosadie.movement WHERE superseded_at IS NULL
