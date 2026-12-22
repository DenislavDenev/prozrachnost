WITH latest AS (SELECT DISTINCT ON (category, year) category, year, as_of, currency,
                  (date_trunc('month', as_of - interval '1 year') + interval '1 month' - interval '1 day')::date AS before
                FROM zdrave.report WHERE superseded_at IS NULL ORDER BY category, year, as_of DESC)
SELECT l.category, l.year, r.reg_no, z.oblast_code, l.as_of, core.to_eur(r.total, l.currency, l.as_of) AS amount_eur,
       r.total AS amount_original, l.currency, core.to_eur(q.total, p.currency, p.as_of) AS previous_eur
FROM latest l
JOIN zdrave.report_row r ON r.category = l.category AND r.as_of = l.as_of AND r.superseded_at IS NULL
JOIN zdrave.rzok z USING (rzok_code)
LEFT JOIN zdrave.report p ON p.category = l.category AND p.as_of = l.before AND p.superseded_at IS NULL
LEFT JOIN zdrave.report_row q ON q.category = p.category AND q.as_of = p.as_of AND q.reg_no = r.reg_no
     AND q.superseded_at IS NULL
