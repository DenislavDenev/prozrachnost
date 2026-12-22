SELECT a.report_year, a.category, a.source_count, l.loaded_at
FROM partii_src.annual_list a JOIN ops.load l USING (load_id) WHERE l.is_current
