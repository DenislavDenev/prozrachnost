SELECT app_id, institution, kind, status, submitted, deadline, decided, outcome, reason, extended, documents, detailed
FROM administracia.request WHERE gone_at IS NULL
