-- dataset: byudzhet.mf
-- title: Фискален резерв към края на месеца (ред 0 е общият размер)
-- key: as_of, row_no
SELECT as_of, row_no, line, amount, currency, original, source_unit FROM pub_byudzhet.reserve_line
