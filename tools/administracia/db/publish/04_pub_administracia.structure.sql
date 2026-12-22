SELECT s.category, s.row_key, s.name, s.iisda_id, s.eik, s.district, m.municipality_code, s.staff_total, s.staff_civil, s.staff_labour,
       s.vacant_total, s.vacant_civil, s.vacant_labour, s.first_seen_at::date
FROM administracia.structure s
LEFT JOIN pub.municipality m ON m.eik = s.eik AND s.category = 'municipality_administrations'
WHERE s.superseded_at IS NULL AND s.gone_at IS NULL
