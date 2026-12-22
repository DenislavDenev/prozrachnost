SELECT 1, l.read_at, (SELECT min(read_at) FROM nablyudatel.sweep WHERE status <> 'held'), l.orgs, l.datasets, l.resources, l.total_records,
       (SELECT max(read_at) FROM nablyudatel.sweep h WHERE h.status = 'held' AND h.read_at > l.read_at)
FROM nablyudatel.sweep l WHERE l.status <> 'held' ORDER BY l.sweep_id DESC LIMIT 1
