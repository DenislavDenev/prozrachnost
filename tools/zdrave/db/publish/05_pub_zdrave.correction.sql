SELECT c.category, date_trunc('month', c.as_of)::date AS month, c.reg_no,
       core.to_eur(c.total - p.total - m.amount, w.currency, c.as_of) AS difference_eur
FROM zdrave.report w
JOIN zdrave.report prev ON prev.category = w.category AND prev.year = w.year AND prev.currency = w.currency
     AND prev.as_of = date_trunc('month', w.as_of)::date - 1 AND prev.superseded_at IS NULL
JOIN zdrave.report_row c ON c.category = w.category AND c.as_of = w.as_of AND c.superseded_at IS NULL
JOIN zdrave.report_row p ON p.category = prev.category AND p.as_of = prev.as_of AND p.reg_no = c.reg_no
     AND p.superseded_at IS NULL
JOIN zdrave.report_month m ON m.category = c.category AND m.as_of = c.as_of AND m.reg_no = c.reg_no
     AND m.month = date_trunc('month', c.as_of)::date AND m.superseded_at IS NULL
WHERE w.superseded_at IS NULL AND w.form = 'ytd' AND abs(c.total - p.total - m.amount) > 1
