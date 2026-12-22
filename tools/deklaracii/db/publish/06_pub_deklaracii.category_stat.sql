WITH has AS (
  SELECT d.year, d.xml_file,
         bool_or(t.section = 'property') AS property, bool_or(t.section = 'vehicle') AS vehicle,
         bool_or(t.section = 'debt') AS debt,
         bool_or(t.section IN ('share', 'company', 'manager', 'sole_trader')) AS company
  FROM deklaracii.declaration d
  JOIN deklaracii.item i USING (declaration_id)
  JOIN deklaracii.decl_table t USING (declaration_id, table_num)
  WHERE d.superseded_at IS NULL
  GROUP BY d.year, d.xml_file
)
SELECT e.year, e.category,
       count(*) FILTER (WHERE e.listed)::int,
       count(DISTINCT e.xml_file)::int,
       count(DISTINCT e.xml_file) FILTER (WHERE d.declaration_id IS NOT NULL)::int,
       count(DISTINCT e.xml_file) FILTER (WHERE h.property)::int,
       count(DISTINCT e.xml_file) FILTER (WHERE h.vehicle)::int,
       count(DISTINCT e.xml_file) FILTER (WHERE h.debt)::int,
       count(DISTINCT e.xml_file) FILTER (WHERE h.company)::int
FROM deklaracii.entry e
LEFT JOIN deklaracii.declaration d ON d.year = e.year AND d.xml_file = e.xml_file AND d.superseded_at IS NULL
LEFT JOIN has h ON h.year = e.year AND h.xml_file = e.xml_file
WHERE e.gone_at IS NULL
GROUP BY e.year, e.category
