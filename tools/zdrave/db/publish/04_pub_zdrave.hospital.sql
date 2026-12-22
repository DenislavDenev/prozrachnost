WITH named AS (SELECT DISTINCT ON (r.reg_no) r.reg_no, r.name, z.oblast_code FROM zdrave.report_row r
               JOIN zdrave.rzok z USING (rzok_code) WHERE r.superseded_at IS NULL
               ORDER BY r.reg_no, r.as_of DESC, r.category),
years AS (SELECT reg_no, extract(year FROM min(as_of))::int AS first_year, extract(year FROM max(as_of))::int AS last_year
          FROM zdrave.report_row WHERE superseded_at IS NULL GROUP BY reg_no)
SELECT n.reg_no, n.name, n.oblast_code, n.reg_no NOT LIKE 'noreg:%' AS numbered, y.first_year, y.last_year
FROM named n JOIN years y USING (reg_no)
