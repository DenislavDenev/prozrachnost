SELECT e.year,
       count(*) FILTER (WHERE e.person_first)::int,
       count(*) FILTER (WHERE e.listed)::int,
       count(DISTINCT e.xml_file)::int,
       count(DISTINCT e.xml_file) FILTER (WHERE d.declaration_id IS NOT NULL)::int,
       count(DISTINCT e.xml_file) FILTER (WHERE d.declaration_id IS NULL AND f.ref IS NOT NULL)::int,
       count(*) FILTER (WHERE e.xml_file IS NULL)::int,
       count(DISTINCT (e.category, e.institution))::int,
       count(DISTINCT e.category)::int,
       (SELECT max(l.loaded_at) FROM ops.load l WHERE l.tool = 'deklaracii' AND l.source = 'list' AND l.ref = e.year::text
          AND l.status IN ('loaded', 'confirmed', 'unchanged'))
FROM deklaracii.entry e
LEFT JOIN deklaracii.declaration d ON d.year = e.year AND d.xml_file = e.xml_file AND d.superseded_at IS NULL
LEFT JOIN (SELECT DISTINCT ref FROM ops.load WHERE tool = 'deklaracii' AND source = 'decl' AND status = 'rejected') f
       ON f.ref = e.year::text || '/' || e.xml_file
WHERE e.gone_at IS NULL
GROUP BY e.year
