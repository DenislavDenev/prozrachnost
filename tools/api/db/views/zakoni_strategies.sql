-- dataset: zakoni.amc
-- title: Стратегическите документи
-- key: doc_key
SELECT doc_key, name, level, policy_area, doc_type, authority, act_pris_id, consultation_reg_num, accepted, expires, active,
       files, source_url
FROM pub_zakoni.strategy_doc
