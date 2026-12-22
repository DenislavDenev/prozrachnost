SELECT period_from, period_to, pollutant, averaging, unit, station, metric, threshold, value, dataset_uri
FROM sreda.air_stat WHERE superseded_at IS NULL
