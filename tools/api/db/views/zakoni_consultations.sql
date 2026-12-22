-- dataset: zakoni.amc
-- title: Обществените консултации: срокове и коментари
-- key: reg_num
SELECT reg_num, number, name, level, act_type, opened, closes, days, short_term, short_term_applies, short_term_reason,
       policy_area, institution_id, institution_name, municipality_id, law_name, law_id, act_pris_id, comment_count, files, source_url
FROM pub_zakoni.consultation
