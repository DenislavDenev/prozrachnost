SELECT extract(year FROM filed)::int, applicant, COALESCE(body_category, ''), COALESCE(body, ''), COALESCE(right_area, ''),
       COALESCE(state, ''), count(*)::int
FROM administracia.complaint WHERE superseded_at IS NULL GROUP BY 1, 2, 3, 4, 5, 6
