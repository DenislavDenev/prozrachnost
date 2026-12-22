SELECT COALESCE(a.day, f.day), energia.hours_in(COALESCE(a.day, f.day)), COALESCE(a.hours, 0), a.mwh, f.mwh
FROM (SELECT day, (count(*) FILTER (WHERE NOT suspect))::integer AS hours, sum(mw) FILTER (WHERE NOT suspect) AS mwh
      FROM energia.load_hour WHERE superseded_at IS NULL GROUP BY day) a
FULL JOIN (SELECT day, sum(mw) AS mwh FROM energia.forecast_hour WHERE superseded_at IS NULL GROUP BY day) f USING (day)
