WITH s AS (SELECT institution, sum(n)::int AS total,
         COALESCE(sum(n) FILTER (WHERE kind = 'person'), 0)::int AS person,
         COALESCE(sum(n) FILTER (WHERE kind = 'legal'), 0)::int AS legal,
         COALESCE(sum(n) FILTER (WHERE status = 'approved'), 0)::int AS approved,
         COALESCE(sum(n) FILTER (WHERE status = 'partial'), 0)::int AS partial,
         COALESCE(sum(n) FILTER (WHERE status = 'refused'), 0)::int AS refused,
         COALESCE(sum(n) FILTER (WHERE status = 'no_info'), 0)::int AS no_info,
         COALESCE(sum(n) FILTER (WHERE status = 'no_decision'), 0)::int AS no_decision,
         COALESCE(sum(n) FILTER (WHERE status = 'forwarded'), 0)::int AS forwarded,
         COALESCE(sum(n) FILTER (WHERE status = 'not_considered'), 0)::int AS not_considered,
         COALESCE(sum(n) FILTER (WHERE status IN ('received', 'awaiting', 'processing', 'reopened')), 0)::int AS open
       FROM administracia.stat WHERE superseded_at IS NULL GROUP BY institution),
     names AS (SELECT institution FROM s
               UNION SELECT institution FROM administracia.request WHERE gone_at IS NULL),
     -- a municipal administration is matched by its EIK (from the register, or the page), never by the name alone
     own AS (SELECT name, max(eik) AS eik FROM administracia.structure
             WHERE superseded_at IS NULL AND gone_at IS NULL GROUP BY name HAVING count(DISTINCT eik) = 1),
     page AS (SELECT institution, max(eik) AS eik FROM administracia.request GROUP BY institution HAVING count(DISTINCT eik) = 1)
SELECT n.institution, COALESCE(page.eik, own.eik), m.municipality_code, s.total, s.person, s.legal, s.approved, s.partial,
       s.refused, s.no_info, s.no_decision, s.forwarded, s.not_considered, s.open
FROM names n
LEFT JOIN s USING (institution)
LEFT JOIN page USING (institution)
LEFT JOIN own ON own.name = n.institution
LEFT JOIN pub.municipality m ON m.eik = COALESCE(page.eik, own.eik)
