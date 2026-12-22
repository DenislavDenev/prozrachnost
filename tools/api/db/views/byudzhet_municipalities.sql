-- dataset: byudzhet.mf
-- title: Показатели на общините по тримесечия (код на общината по ЕКАТТЕ)
-- key: as_of, kind, municipality_code, measure
SELECT as_of, kind, municipality_code, measure, amount, currency, original, source_unit
FROM pub_byudzhet.municipal_value
