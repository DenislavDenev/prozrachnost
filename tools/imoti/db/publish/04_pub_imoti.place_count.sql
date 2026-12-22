SELECT month, municipality_code, act_type_id, kinds, n FROM imoti.place_count WHERE superseded_at IS NULL AND municipality_code IS NOT NULL
