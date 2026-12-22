-- window: year = %(year)s
SELECT d.year, d.xml_file, t.table_num, t.section, t.description, t.declared, t.disabled
FROM deklaracii.decl_table t JOIN deklaracii.declaration d USING (declaration_id)
WHERE d.superseded_at IS NULL
