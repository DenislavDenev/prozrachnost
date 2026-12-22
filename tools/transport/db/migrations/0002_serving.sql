-- The serving layer of Транспорт: the finished tables its pages read, filled only by a publication (db/publish/*.sql).
DO $$ BEGIN IF to_regnamespace('pub_transport') IS NULL THEN CREATE SCHEMA pub_transport; END IF; END $$;
COMMENT ON SCHEMA pub_transport IS 'Транспорт, слой за показване.';

CREATE TABLE pub_transport.route (
  route_id   text NOT NULL,
  short_name text NOT NULL,
  long_name  text NOT NULL,
  route_type integer NOT NULL,
  color      text NOT NULL,
  gone_at    timestamptz,
  CONSTRAINT route_pk PRIMARY KEY (route_id)
);
CREATE TABLE pub_transport.stop (
  stop_id text NOT NULL,
  code    text NOT NULL,
  name    text NOT NULL,
  lat     numeric NOT NULL,
  lon     numeric NOT NULL,
  gone_at timestamptz,
  CONSTRAINT stop_pk PRIMARY KEY (stop_id)
);
CREATE TABLE pub_transport.day (LIKE transport.day, CONSTRAINT day_pk PRIMARY KEY (service_date));
CREATE TABLE pub_transport.route_day (LIKE transport.route_day, CONSTRAINT route_day_pk PRIMARY KEY (service_date, route_id),
  CONSTRAINT route_day_route_fk FOREIGN KEY (route_id) REFERENCES pub_transport.route (route_id) DEFERRABLE INITIALLY DEFERRED);
CREATE TABLE pub_transport.route_hour (LIKE transport.route_hour,
  CONSTRAINT route_hour_pk PRIMARY KEY (service_date, route_id, hour),
  CONSTRAINT route_hour_route_fk FOREIGN KEY (route_id) REFERENCES pub_transport.route (route_id) DEFERRABLE INITIALLY DEFERRED);
CREATE TABLE pub_transport.stop_day (LIKE transport.stop_day, CONSTRAINT stop_day_pk PRIMARY KEY (service_date, stop_id),
  CONSTRAINT stop_day_stop_fk FOREIGN KEY (stop_id) REFERENCES pub_transport.stop (stop_id) DEFERRABLE INITIALLY DEFERRED);
CREATE INDEX route_day_route_idx ON pub_transport.route_day (route_id, service_date);
CREATE INDEX stop_day_stop_idx ON pub_transport.stop_day (stop_id, service_date);
CREATE TABLE pub_transport.source_state (
  source    text NOT NULL,
  last_read timestamptz NOT NULL,
  last_ok   timestamptz,
  status    text NOT NULL,
  error     text,
  rows      integer,
  CONSTRAINT source_state_pk PRIMARY KEY (source)
);

COMMENT ON TABLE pub_transport.route IS 'Линиите на градския транспорт в София.';
COMMENT ON TABLE pub_transport.stop IS 'Спирките и координатите им.';
COMMENT ON TABLE pub_transport.day IS 'Курсове и закъснения за цялата мрежа по дни.';
COMMENT ON TABLE pub_transport.route_day IS 'Курсове и закъснения по линия и ден.';
COMMENT ON TABLE pub_transport.route_hour IS 'Закъснения по линия, ден и час.';
COMMENT ON TABLE pub_transport.stop_day IS 'Закъснения по спирка и ден.';
COMMENT ON TABLE pub_transport.source_state IS 'Последното четене на всеки източник.';

DO $$ BEGIN
  IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'transport_web') THEN
    GRANT USAGE ON SCHEMA pub_transport TO transport_web;
    GRANT SELECT ON ALL TABLES IN SCHEMA pub_transport TO transport_web;
    ALTER DEFAULT PRIVILEGES IN SCHEMA pub_transport GRANT SELECT ON TABLES TO transport_web;
  END IF;
END $$;
