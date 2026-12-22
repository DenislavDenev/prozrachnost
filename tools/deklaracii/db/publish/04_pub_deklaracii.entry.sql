-- window: year = %(year)s
SELECT e.year, e.entry_id, e.category, e.institution, e.declarant, e.position, e.xml_file, e.listed,
       d.declaration_id IS NOT NULL, e.xml_file IS NOT NULL AND d.declaration_id IS NULL AND f.ref IS NOT NULL
FROM deklaracii.entry e
LEFT JOIN deklaracii.declaration d ON d.year = e.year AND d.xml_file = e.xml_file AND d.superseded_at IS NULL
LEFT JOIN (SELECT DISTINCT ref FROM ops.load WHERE tool = 'deklaracii' AND source = 'decl' AND status = 'rejected') f
       ON f.ref = e.year::text || '/' || e.xml_file
WHERE e.gone_at IS NULL
