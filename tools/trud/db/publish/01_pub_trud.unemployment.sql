SELECT month, place, oblast_code, registered, delta, hired, youth, long_term, vacancies, rate, rate_delta, mismatch, file_url
FROM trud.unemployment WHERE superseded_at IS NULL
