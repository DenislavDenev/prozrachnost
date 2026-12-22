WITH newest AS (SELECT DISTINCT ON (category, month) category, month, as_of FROM zdrave.report_month
                WHERE superseded_at IS NULL ORDER BY category, month, as_of DESC)
SELECT m.category, m.month, m.reg_no, core.to_eur(m.amount, r.currency, m.month) AS amount_eur, m.as_of
FROM newest n
JOIN zdrave.report_month m ON m.category = n.category AND m.month = n.month AND m.as_of = n.as_of AND m.superseded_at IS NULL
JOIN zdrave.report r ON r.category = m.category AND r.as_of = m.as_of AND r.superseded_at IS NULL
WHERE m.amount IS NOT NULL
