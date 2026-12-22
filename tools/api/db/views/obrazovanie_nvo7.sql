-- dataset: obrazovanie.nvo7
-- title: НВО след VII клас по училища и предмети
-- key: school_year, neispuo, subject
SELECT e.school_year, e.neispuo, s.name AS school, s.municipality_code, e.subject, e.takers, e.score, e.scale
FROM pub_obrazovanie.exam_result e
JOIN pub_obrazovanie.school s ON s.school_year = e.school_year AND s.neispuo = e.neispuo
