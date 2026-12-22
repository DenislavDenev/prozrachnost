-- dataset: obrazovanie.nvo
-- title: Национално външно оценяване след IV и X клас по училища
-- key: resource, neispuo, subject
SELECT r.resource, r.neispuo, r.subject, p.exam, p.school_year, r.school, r.oblast, r.municipality, r.town,
       r.municipality_code, r.ekatte, r.takers, r.score
FROM pub_obrazovanie.nvo_result r
JOIN pub_obrazovanie.nvo_publication p ON p.resource = r.resource
