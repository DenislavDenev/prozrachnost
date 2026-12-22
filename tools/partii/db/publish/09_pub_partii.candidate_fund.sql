SELECT d.load_id, d.row_no, d.erik_id, d.participant_label, d.participant_id, d.role, d.fund_day, d.money, d.in_kind, d.decl,
       s.candidate_name::pub.role_name
FROM partii.candidate_fund d JOIN partii_src.candidate_fund s USING (load_id, row_no)
WHERE EXISTS (SELECT 1 FROM partii.reading r WHERE r.load_id = d.load_id)
