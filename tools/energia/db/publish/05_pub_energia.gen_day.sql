SELECT day, fuel, energia.hours_in(day), count(mw)::integer, sum(mw)
FROM energia.gen_hour WHERE superseded_at IS NULL GROUP BY day, fuel
