-- window: year = %(year)s
SELECT d.year, d.xml_file, i.table_num, i.row_no, t.section, i.group_label, i.kind, i.make, m.name_bg, i.area,
       i.area_unit, i.built_m2, i.year_acquired, i.belongs_to, i.share, i.amount, i.currency, i.equivalent,
       i.equivalent_currency, i.family_amount, i.basis, i.origin, i.interest_pct, i.in_bg, i.abroad, i.company_name,
       i.declared_eik, i.company_eik, i.role, i.holdings, i.party, i.party_name, i.by_declarant, i.for_declarant,
       i.by_family, i.for_family, i.third_parties, i.unreadable
FROM deklaracii.item i
JOIN deklaracii.declaration d USING (declaration_id)
JOIN deklaracii.decl_table t USING (declaration_id, table_num)
LEFT JOIN core.municipality m USING (municipality_code)
WHERE d.superseded_at IS NULL
