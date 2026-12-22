-- The serving layer of Енергия: the finished tables its pages read, and nothing else do they read.
-- It is filled only by a publication (db/publish/*.sql through pipeline.publish()).
DO $$ BEGIN IF to_regnamespace('pub_energia') IS NULL THEN CREATE SCHEMA pub_energia; END IF; END $$;
COMMENT ON SCHEMA pub_energia IS 'Енергия, слой за показване.';

CREATE TABLE pub_energia.fuel (
  fuel       text NOT NULL,
  name_bg    text NOT NULL,
  renewable  boolean NOT NULL,
  generation boolean NOT NULL,
  ord        smallint NOT NULL,
  CONSTRAINT fuel_pk PRIMARY KEY (fuel)
);

CREATE TABLE pub_energia.load_hour (
  day         date NOT NULL,
  hour        smallint NOT NULL,
  at          timestamptz NOT NULL,
  mw          numeric,
  suspect     boolean NOT NULL,
  forecast_mw numeric,
  CONSTRAINT load_hour_pk PRIMARY KEY (day, hour)
);

CREATE TABLE pub_energia.load_day (
  day          date NOT NULL,
  expected     integer NOT NULL,
  hours        integer NOT NULL,
  mwh          numeric,
  forecast_mwh numeric,
  CONSTRAINT load_day_pk PRIMARY KEY (day)
);

CREATE TABLE pub_energia.gen_hour (
  day  date NOT NULL,
  hour smallint NOT NULL,
  at   timestamptz NOT NULL,
  fuel text NOT NULL,
  mw   numeric,
  CONSTRAINT gen_hour_pk PRIMARY KEY (day, fuel, hour),
  CONSTRAINT gen_hour_fuel_fk FOREIGN KEY (fuel) REFERENCES pub_energia.fuel (fuel) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE pub_energia.gen_day (
  day      date NOT NULL,
  fuel     text NOT NULL,
  expected integer NOT NULL,
  hours    integer NOT NULL,
  mwh      numeric,
  CONSTRAINT gen_day_pk PRIMARY KEY (day, fuel),
  CONSTRAINT gen_day_fuel_fk FOREIGN KEY (fuel) REFERENCES pub_energia.fuel (fuel) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE pub_energia.gas_price (
  month    date NOT NULL,
  eur_mwh  numeric NOT NULL,
  bgn_mwh  numeric,
  decision text NOT NULL,
  CONSTRAINT gas_price_pk PRIMARY KEY (month)
);

CREATE TABLE pub_energia.source_state (
  source    text NOT NULL,
  last_read timestamptz NOT NULL,
  last_ok   timestamptz,
  status    text NOT NULL,
  error     text,
  rows      integer,
  CONSTRAINT source_state_pk PRIMARY KEY (source)
);

CREATE TABLE pub_energia.source_problem (
  source    text NOT NULL,
  ref       text NOT NULL,
  status    text NOT NULL,
  error     text,
  last_read timestamptz NOT NULL,
  CONSTRAINT source_problem_pk PRIMARY KEY (source, ref)
);

COMMENT ON TABLE pub_energia.fuel IS 'Видовете централи.';
COMMENT ON TABLE pub_energia.load_hour IS 'Товар и прогноза по часове.';
COMMENT ON TABLE pub_energia.load_day IS 'Потреблението по дни в MWh; hours са часовете с използваема стойност.';
COMMENT ON TABLE pub_energia.gen_hour IS 'Производството по часове и вид централа.';
COMMENT ON TABLE pub_energia.gen_day IS 'Производството по дни и вид централа в MWh.';
COMMENT ON TABLE pub_energia.gas_price IS 'Регулираната цена на природния газ по месеци.';
COMMENT ON TABLE pub_energia.source_state IS 'Последното четене на всеки източник.';
COMMENT ON TABLE pub_energia.source_problem IS 'Ресурси със задържан или отхвърлен последен прочит.';

-- The web role reads the serving layer only.
DO $$ BEGIN
  IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'energia_web') THEN
    GRANT USAGE ON SCHEMA pub_energia TO energia_web;
    GRANT SELECT ON ALL TABLES IN SCHEMA pub_energia TO energia_web;
    ALTER DEFAULT PRIVILEGES IN SCHEMA pub_energia GRANT SELECT ON TABLES TO energia_web;
  END IF;
END $$;
