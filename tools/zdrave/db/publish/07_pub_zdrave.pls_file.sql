SELECT effective, url, products, lag(effective) OVER (ORDER BY effective) AS previous
FROM zdrave.pls_file WHERE superseded_at IS NULL
