SELECT category, as_of, year, form, currency, url, core.to_eur(stated_total, currency, as_of) AS total_eur,
       core.to_eur(stated_month, currency, as_of) AS month_eur, stated_count, hospitals, notes
FROM zdrave.report WHERE superseded_at IS NULL
