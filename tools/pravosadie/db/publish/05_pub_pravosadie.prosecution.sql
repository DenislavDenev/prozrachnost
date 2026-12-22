SELECT report, indicator, year, value, share, footnote, mismatch, report_year, revised, n
FROM (SELECT DISTINCT ON (report, indicator, year) report, indicator, year, value, share, footnote, mismatch, report_year, n
      FROM pravosadie.prosecution WHERE superseded_at IS NULL
      ORDER BY report, indicator, year, report_year DESC) shown
JOIN (SELECT report, indicator, year, count(DISTINCT value) > 1 AS revised FROM pravosadie.prosecution
      WHERE superseded_at IS NULL GROUP BY report, indicator, year) r USING (report, indicator, year)
