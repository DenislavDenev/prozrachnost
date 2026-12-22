-- dataset: obrazovanie.context
-- title: Ученици по класове и вид на институцията
-- key: school_year, kind, grade
SELECT school_year, kind, grade, students FROM pub_obrazovanie.context_grade
