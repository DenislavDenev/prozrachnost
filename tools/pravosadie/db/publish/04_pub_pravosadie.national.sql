-- One figure for a year is given by up to three publications. The latest one is shown, but a total row that is not the
-- sum of its own groups gives way to an earlier publication where it is.
SELECT grp, indicator, year, value, year_file, sum_ok, revised
FROM (SELECT DISTINCT ON (grp, indicator, year) grp, indicator, year, value, year_file, sum_ok
      FROM pravosadie.summary WHERE superseded_at IS NULL
      ORDER BY grp, indicator, year, (value IS NULL), sum_ok DESC, year_file DESC) shown
JOIN (SELECT grp, indicator, year, count(DISTINCT value) > 1 AS revised FROM pravosadie.summary
      WHERE superseded_at IS NULL GROUP BY grp, indicator, year) r USING (grp, indicator, year)
