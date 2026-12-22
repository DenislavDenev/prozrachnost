WITH files AS (SELECT effective, lag(effective) OVER (ORDER BY effective) AS previous FROM zdrave.pls_file
               WHERE superseded_at IS NULL),
product AS (SELECT * FROM zdrave.pls_product WHERE superseded_at IS NULL)
SELECT f.effective, 'added' AS change, n.key, n.atc, n.inn, n.product, n.form, n.strength, n.unit, n.pack, n.holder
FROM files f JOIN product n ON n.effective = f.effective
WHERE f.previous IS NOT NULL AND NOT EXISTS (SELECT 1 FROM product o WHERE o.effective = f.previous AND o.key = n.key)
UNION ALL
SELECT f.effective, 'removed', o.key, o.atc, o.inn, o.product, o.form, o.strength, o.unit, o.pack, o.holder
FROM files f JOIN product o ON o.effective = f.previous
WHERE NOT EXISTS (SELECT 1 FROM product n WHERE n.effective = f.effective AND n.key = o.key)
