WITH latest AS (SELECT DISTINCT ON (category, year) category, year, as_of, currency FROM zdrave.report
                WHERE superseded_at IS NULL ORDER BY category, year, as_of DESC)
SELECT l.category, l.year, r.reg_no, z.oblast_code, l.as_of, core.to_eur(r.total, l.currency, l.as_of) AS amount_eur,
       r.total AS amount_original, l.currency
FROM latest l
JOIN zdrave.report_row r ON r.category = l.category AND r.as_of = l.as_of AND r.superseded_at IS NULL
JOIN zdrave.rzok z USING (rzok_code)
