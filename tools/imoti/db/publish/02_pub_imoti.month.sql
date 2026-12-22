SELECT month, resource_uri, has_data, documents, in_month, other_month, no_date, multi_municipality, no_municipality, identical
FROM imoti.month WHERE superseded_at IS NULL
