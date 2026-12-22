SELECT COALESCE(a.day, f.day), COALESCE(a.hour, f.hour), COALESCE(a.at, f.at), a.mw, COALESCE(a.suspect, false), f.mw
FROM (SELECT * FROM energia.load_hour WHERE superseded_at IS NULL) a
FULL JOIN (SELECT * FROM energia.forecast_hour WHERE superseded_at IS NULL) f USING (day, hour)
