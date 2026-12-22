-- dataset: obrazovanie.dzi
-- title: Държавни зрелостни изпити по училища, предмети и сесии
-- key: resource, row_number, subject
SELECT r.resource, r.row_number, r.subject, p.school_year, p.session, p.kind, r.is_school, r.neispuo, r.school, r.oblast,
       r.municipality, r.town, r.municipality_code, r.ekatte, r.takers, r.score
FROM pub_obrazovanie.dzi_result r
JOIN pub_obrazovanie.dzi_publication p ON p.resource = r.resource
