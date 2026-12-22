-- dataset: obrazovanie.status
-- title: Списъците на защитените, средищните и иновативните училища
-- key: resource, row_number
SELECT r.resource, r.row_number, p.kind, p.school_year, r.neispuo, r.name, r.town, r.scope, r.is_school
FROM pub_obrazovanie.status_row r
JOIN pub_obrazovanie.status_publication p ON p.resource = r.resource
