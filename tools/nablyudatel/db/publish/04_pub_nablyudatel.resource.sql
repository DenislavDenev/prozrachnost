SELECT r.uri, r.dataset_uri, r.name, r.version, r.created_at, r.updated_at, r.gone_at, c.versions, c.last_at
FROM nablyudatel.resource r LEFT JOIN nablyudatel.copy c ON c.resource_uri = r.uri
