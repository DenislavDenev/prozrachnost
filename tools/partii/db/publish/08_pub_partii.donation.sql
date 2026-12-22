WITH eligible AS (
  SELECT d.*, s.private_name,
         d.donor_kind IN ('legal','sole_trader') OR coalesce(d.money + d.in_kind >= e.threshold_eur, false) AS individual
  FROM partii.donation d JOIN partii_src.donation s USING (load_id, row_no)
  JOIN partii.election e ON e.erik_id = d.erik_id
  WHERE EXISTS (SELECT 1 FROM partii.reading r WHERE r.load_id = d.load_id)
)
SELECT load_id, row_no, erik_id, row_key, ordinal, participant_id, donation_day, kind, stated_kind,
       money, in_kind, decl, donor_kind,
       CASE WHEN donor_kind = 'sole_trader' THEN private_name::text ELSE donor_name END,
       CASE WHEN donor_kind = 'person' THEN core.mask_name(private_name) END, 1
FROM eligible WHERE individual
UNION ALL
SELECT load_id, -min(row_no), erik_id, 'summary-' || participant_id, 1, participant_id, NULL, 'summary', 'summary',
       sum(money), sum(in_kind), 'summary', 'summary', NULL, NULL, count(*)::integer
FROM eligible WHERE NOT individual GROUP BY load_id, erik_id, participant_id
