-- dataset: zakoni.amc
-- title: Връзките между актовете
-- key: pris_id, ord
SELECT pris_id, ord, relation_type, related_pris_id, related_in_data, act_type, act_name FROM pub_zakoni.act_relation
