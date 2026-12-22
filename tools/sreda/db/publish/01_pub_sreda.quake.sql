SELECT event_id, occurred_at, lat, lon, depth_km, mag, region, municipality_code, map_x, map_y, gone_at
FROM sreda.quake WHERE superseded_at IS NULL
