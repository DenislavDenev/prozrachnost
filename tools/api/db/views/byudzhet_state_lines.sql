-- dataset: byudzhet.mf
-- title: Държавен бюджет по пера: закон и изпълнение
-- key: period_end, row_no
SELECT period_end, row_no, line, law_amount, actual_amount, pct, currency, law_original, actual_original, source_unit
FROM pub_byudzhet.state_line
