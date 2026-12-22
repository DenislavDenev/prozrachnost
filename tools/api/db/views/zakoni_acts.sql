-- dataset: zakoni.amc
-- title: Актовете на Министерския съвет
-- key: pris_id
SELECT pris_id, doc_num, accepted, year, act_type, about, legal_reason, importer, protocol, consultation_reg_num,
       gazette_number, gazette_year, active, confidential, origin, tags, source_url
FROM pub_zakoni.act
