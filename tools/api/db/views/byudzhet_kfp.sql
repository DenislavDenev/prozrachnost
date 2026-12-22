-- dataset: byudzhet.mf
-- title: Консолидирана фискална програма, натрупано от началото на годината
-- key: period_end, row_no, col_no
SELECT period_end, row_no, col_no, budget_type, item, amount, currency, original, source_unit
FROM pub_byudzhet.kfp_value
