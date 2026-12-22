-- Транспорт in the shared database: the landing zone transport_src and the clean tables transport.
-- The ledger (runs, files, loads, holds, changes, checks) is the shared schema ops.
DO $$ BEGIN
  IF to_regnamespace('transport_src') IS NULL THEN CREATE SCHEMA transport_src; END IF;
  IF to_regnamespace('transport') IS NULL THEN CREATE SCHEMA transport; END IF;
END $$;
COMMENT ON SCHEMA transport_src IS 'Транспорт, приемна зона: линиите и спирките, както са в разписанието.';
COMMENT ON SCHEMA transport IS 'Транспорт: разписанието по дни, наблюдаваните закъснения и сборовете по ден.';

CREATE TABLE transport_src.route (
  load_id    bigint NOT NULL,
  route_id   text NOT NULL,
  short_name text NOT NULL,
  long_name  text NOT NULL,
  route_type integer NOT NULL,
  color      text NOT NULL,
  CONSTRAINT route_pk PRIMARY KEY (load_id, route_id),
  CONSTRAINT route_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE transport_src.route IS 'routes.txt от едно четене на разписанието.';

CREATE TABLE transport_src.stop (
  load_id bigint NOT NULL,
  stop_id text NOT NULL,
  code    text NOT NULL,
  name    text NOT NULL,
  lat     numeric NOT NULL,
  lon     numeric NOT NULL,
  CONSTRAINT stop_pk PRIMARY KEY (load_id, stop_id),
  CONSTRAINT stop_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE transport_src.stop IS 'stops.txt от едно четене на разписанието.';

CREATE TABLE transport.route (
  route_id   text NOT NULL,
  short_name text NOT NULL,
  long_name  text NOT NULL,
  route_type integer NOT NULL,
  color      text NOT NULL,
  gone_at    timestamptz,
  CONSTRAINT route_pk PRIMARY KEY (route_id)
);
COMMENT ON TABLE transport.route IS 'Линиите. Изчезналата линия получава gone_at; промените са в ops.change_log.';

CREATE TABLE transport.stop (
  stop_id text NOT NULL,
  code    text NOT NULL,
  name    text NOT NULL,
  lat     numeric NOT NULL,
  lon     numeric NOT NULL,
  gone_at timestamptz,
  CONSTRAINT stop_pk PRIMARY KEY (stop_id)
);
COMMENT ON TABLE transport.stop IS 'Спирките. Изчезналата спирка получава gone_at.';

CREATE TABLE transport.pattern (
  pattern_id bigint GENERATED ALWAYS AS IDENTITY,
  key        text NOT NULL,
  stop_ids   text[] NOT NULL,
  offsets    integer[] NOT NULL,
  CONSTRAINT pattern_pk PRIMARY KEY (pattern_id),
  CONSTRAINT pattern_uq UNIQUE (key)
);
COMMENT ON TABLE transport.pattern IS 'Редица от спирки и минутите до всяка от тръгването. Еднаква за много курсове.';

CREATE TABLE transport.trip_day (
  service_date date NOT NULL,
  trip_id      text NOT NULL,
  route_id     text NOT NULL,
  direction    smallint,
  pattern_id   bigint NOT NULL,
  start_s      integer NOT NULL,
  delays       smallint[],
  seen         boolean NOT NULL DEFAULT false,
  cancelled    boolean NOT NULL DEFAULT false,
  CONSTRAINT trip_day_pk PRIMARY KEY (service_date, trip_id),
  CONSTRAINT trip_day_pattern_fk FOREIGN KEY (pattern_id) REFERENCES transport.pattern (pattern_id),
  CONSTRAINT trip_day_route_fk FOREIGN KEY (route_id) REFERENCES transport.route (route_id)
) WITH (fillfactor = 80);
CREATE INDEX trip_day_trip_idx ON transport.trip_day (trip_id);
COMMENT ON TABLE transport.trip_day IS 'Един курс в един ден: разписанието и наблюдаваното закъснение при всяка спирка. Пази се 90 дни.';
COMMENT ON COLUMN transport.trip_day.delays IS 'Секунди след разписанието по реда на спирките от pattern; NULL = не е наблюдавано.';
COMMENT ON COLUMN transport.trip_day.start_s IS 'Секунди от началото на транспортния ден (пладне минус 12 часа).';

CREATE TABLE transport.reading (
  from_at      timestamptz NOT NULL,
  first_ok_at  timestamptz,
  last_ok_at   timestamptz,
  polls_ok     integer NOT NULL,
  polls_failed integer NOT NULL,
  matched      integer NOT NULL,
  unmatched    integer NOT NULL,
  CONSTRAINT reading_pk PRIMARY KEY (from_at)
);
COMMENT ON TABLE transport.reading IS 'Четенията на GTFS-RT, събрани за около 10 минути.';

CREATE TABLE transport.gap (
  from_at timestamptz NOT NULL,
  to_at   timestamptz NOT NULL,
  CONSTRAINT gap_pk PRIMARY KEY (from_at),
  CONSTRAINT gap_order CHECK (to_at > from_at)
);
COMMENT ON TABLE transport.gap IS 'Периоди без успешно четене над 5 минути. Курсове в тях не се броят.';

CREATE TABLE transport.day (
  service_date date NOT NULL,
  planned      integer NOT NULL,
  observable   integer NOT NULL,
  seen         integer NOT NULL,
  cancelled    integer NOT NULL,
  passes       integer NOT NULL,
  on_time      integer NOT NULL,
  early        integer NOT NULL,
  late         integer NOT NULL,
  median_s     integer,
  p90_s        integer,
  gap_s        integer NOT NULL,
  CONSTRAINT day_pk PRIMARY KEY (service_date)
);
COMMENT ON TABLE transport.day IS 'Сбор за един транспортен ден в цялата мрежа.';

CREATE TABLE transport.route_day (
  service_date date NOT NULL,
  route_id     text NOT NULL,
  planned      integer NOT NULL,
  observable   integer NOT NULL,
  seen         integer NOT NULL,
  cancelled    integer NOT NULL,
  passes       integer NOT NULL,
  on_time      integer NOT NULL,
  early        integer NOT NULL,
  late         integer NOT NULL,
  median_s     integer,
  p90_s        integer,
  CONSTRAINT route_day_pk PRIMARY KEY (service_date, route_id)
);
COMMENT ON TABLE transport.route_day IS 'Сбор за една линия в един транспортен ден.';

CREATE TABLE transport.route_hour (
  service_date date NOT NULL,
  route_id     text NOT NULL,
  hour         smallint NOT NULL,
  passes       integer NOT NULL,
  on_time      integer NOT NULL,
  median_s     integer NOT NULL,
  CONSTRAINT route_hour_pk PRIMARY KEY (service_date, route_id, hour)
);
COMMENT ON TABLE transport.route_hour IS 'Сбор за линия и час от разписанието (местно време).';

CREATE TABLE transport.stop_day (
  service_date date NOT NULL,
  stop_id      text NOT NULL,
  passes       integer NOT NULL,
  on_time      integer NOT NULL,
  median_s     integer NOT NULL,
  CONSTRAINT stop_day_pk PRIMARY KEY (service_date, stop_id)
);
COMMENT ON TABLE transport.stop_day IS 'Сбор за спирка в един транспортен ден.';

-- new values fill and replace, a NULL never erases what was seen
CREATE FUNCTION transport.merge_delays(old smallint[], new smallint[]) RETURNS smallint[]
LANGUAGE sql IMMUTABLE AS $$
  SELECT ARRAY(SELECT COALESCE(new[i], old[i])
               FROM generate_series(1, GREATEST(COALESCE(cardinality(old), 0), COALESCE(cardinality(new), 0))) i
               ORDER BY i)
$$;

CREATE VIEW transport.source_state AS
SELECT DISTINCT ON (l.source) l.source, l.loaded_at AS last_read,
       (SELECT max(o.loaded_at) FROM ops.load o WHERE o.tool = l.tool AND o.source = l.source
          AND o.status IN ('loaded', 'confirmed', 'unchanged')) AS last_ok,
       CASE WHEN l.status IN ('loaded', 'confirmed', 'unchanged') THEN 'ok' WHEN l.status = 'held' THEN 'held' ELSE 'invalid' END AS status,
       l.reason AS error, l.rows
FROM ops.load l
WHERE l.tool = 'transport'
ORDER BY l.source, l.loaded_at DESC, l.load_id DESC;
COMMENT ON VIEW transport.source_state IS 'Последното четене на всеки източник: кога и с какъв резултат.';
