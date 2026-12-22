SELECT day, code, max(description) AS description, sum(count)::int AS count,
       sum(core.to_eur(amount, currency, day)) AS amount_eur
FROM zdrave.sebra WHERE superseded_at IS NULL GROUP BY day, code
