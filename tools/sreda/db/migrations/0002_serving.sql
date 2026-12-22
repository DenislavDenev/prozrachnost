-- The serving layer of Околна среда: the finished tables its pages read, and nothing else do they read.
-- It is filled only by a publication (db/publish/*.sql through pipeline.publish()) and points only to pub.*.
DO $$ BEGIN IF to_regnamespace('pub_sreda') IS NULL THEN CREATE SCHEMA pub_sreda; END IF; END $$;
COMMENT ON SCHEMA pub_sreda IS 'Околна среда, слой за показване.';

CREATE TABLE pub_sreda.quake (
  event_id          bigint NOT NULL,
  occurred_at       timestamptz NOT NULL,
  lat               numeric NOT NULL,
  lon               numeric NOT NULL,
  depth_km          numeric NOT NULL,
  mag               numeric NOT NULL,
  region            text NOT NULL,
  municipality_code text,
  map_x             numeric NOT NULL,
  map_y             numeric NOT NULL,
  gone_at           timestamptz,
  CONSTRAINT quake_pk PRIMARY KEY (event_id),
  CONSTRAINT quake_municipality_fk FOREIGN KEY (municipality_code) REFERENCES pub.municipality (municipality_code) DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX quake_time_idx ON pub_sreda.quake (occurred_at);

CREATE TABLE pub_sreda.fire_month (
  month     date NOT NULL,
  fires     integer NOT NULL,
  area_dka  numeric NOT NULL,
  crown_dka numeric NOT NULL,
  CONSTRAINT fire_month_pk PRIMARY KEY (month)
);

CREATE TABLE pub_sreda.fire_oblast (
  month       date NOT NULL,
  oblast_code text NOT NULL,
  fires       integer NOT NULL,
  area_dka    numeric NOT NULL,
  crown_dka   numeric NOT NULL,
  CONSTRAINT fire_oblast_pk PRIMARY KEY (month, oblast_code),
  CONSTRAINT fire_oblast_month_fk FOREIGN KEY (month) REFERENCES pub_sreda.fire_month (month) DEFERRABLE INITIALLY DEFERRED,
  CONSTRAINT fire_oblast_oblast_fk FOREIGN KEY (oblast_code) REFERENCES pub.oblast (oblast_code) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE pub_sreda.fire_breakdown (
  month    date NOT NULL,
  section  text NOT NULL,
  category text NOT NULL,
  value    numeric NOT NULL,
  CONSTRAINT fire_breakdown_pk PRIMARY KEY (month, section, category),
  CONSTRAINT fire_breakdown_month_fk FOREIGN KEY (month) REFERENCES pub_sreda.fire_month (month) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE pub_sreda.gamma (
  measured_on date NOT NULL,
  network     text NOT NULL,
  station     text NOT NULL,
  value_usvh  numeric,
  note        text,
  measured_at timestamptz NOT NULL,
  CONSTRAINT gamma_pk PRIMARY KEY (measured_on, network, station)
);

CREATE TABLE pub_sreda.air_day (
  day         date NOT NULL,
  exceedances integer NOT NULL,
  dataset_uri text NOT NULL,
  CONSTRAINT air_day_pk PRIMARY KEY (day)
);

CREATE TABLE pub_sreda.air_exceedance (
  day       date NOT NULL,
  station   text NOT NULL,
  pollutant text NOT NULL,
  averaging text NOT NULL,
  ratio     numeric NOT NULL,
  threshold numeric NOT NULL,
  unit      text NOT NULL,
  CONSTRAINT air_exceedance_pk PRIMARY KEY (day, station, pollutant, averaging),
  CONSTRAINT air_exceedance_day_fk FOREIGN KEY (day) REFERENCES pub_sreda.air_day (day) DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX air_exceedance_station_idx ON pub_sreda.air_exceedance (station, day);

CREATE TABLE pub_sreda.air_stat (
  period_from date NOT NULL,
  period_to   date NOT NULL,
  pollutant   text NOT NULL,
  averaging   text NOT NULL,
  unit        text NOT NULL,
  station     text NOT NULL,
  metric      text NOT NULL,
  threshold   numeric,
  value       numeric,
  dataset_uri text NOT NULL,
  CONSTRAINT air_stat_pk PRIMARY KEY (period_from, period_to, pollutant, averaging, station, metric)
);
CREATE INDEX air_stat_station_idx ON pub_sreda.air_stat (station, period_from);

CREATE TABLE pub_sreda.source_state (
  source    text NOT NULL,
  last_read timestamptz NOT NULL,
  last_ok   timestamptz,
  status    text NOT NULL,
  error     text,
  rows      integer,
  CONSTRAINT source_state_pk PRIMARY KEY (source)
);

CREATE TABLE pub_sreda.source_problem (
  source    text NOT NULL,
  ref       text NOT NULL,
  status    text NOT NULL,
  error     text,
  last_read timestamptz NOT NULL,
  CONSTRAINT source_problem_pk PRIMARY KEY (source, ref)
);

COMMENT ON TABLE pub_sreda.quake IS 'Земетресенията, натрупани от НИГГГ-БАН.';
COMMENT ON TABLE pub_sreda.fire_month IS 'Горските пожари по месеци за страната, по ИАГ.';
COMMENT ON TABLE pub_sreda.fire_oblast IS 'Горските пожари по месеци и области.';
COMMENT ON TABLE pub_sreda.fire_breakdown IS 'Разбивките на ИАГ по месеци.';
COMMENT ON TABLE pub_sreda.gamma IS 'Гама фонът по станция и ден, по АЯР.';
COMMENT ON TABLE pub_sreda.air_day IS 'Дните с бюлетин на ИАОС и броят превишения.';
COMMENT ON TABLE pub_sreda.air_exceedance IS 'Превишенията по станция и ден, в пъти над прага.';
COMMENT ON TABLE pub_sreda.air_stat IS 'Тримесечните обобщения на ИАОС по станция и замърсител.';
COMMENT ON TABLE pub_sreda.source_state IS 'Последното четене на всеки източник.';
COMMENT ON TABLE pub_sreda.source_problem IS 'Ресурси със задържан или отхвърлен последен прочит.';

-- The web role reads the serving layer only.
DO $$ BEGIN
  IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'sreda_web') THEN
    GRANT USAGE ON SCHEMA pub_sreda TO sreda_web;
    GRANT SELECT ON ALL TABLES IN SCHEMA pub_sreda TO sreda_web;
    ALTER DEFAULT PRIVILEGES IN SCHEMA pub_sreda GRANT SELECT ON TABLES TO sreda_web;
  END IF;
END $$;
