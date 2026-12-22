-- window: year = %(year)s
SELECT year, xml_file, form, declarant, work, position, entry_number, entry_date, decl_type, decl_year, decl_date,
       reversal, read_at
FROM deklaracii.declaration WHERE superseded_at IS NULL
