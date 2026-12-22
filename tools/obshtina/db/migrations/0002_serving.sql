-- The serving layer of Моята община: the current observations and the state of each read. The pages read nothing
-- else, and it points only to the shared serving tables pub.*.
DO $$ BEGIN IF to_regnamespace('pub_obshtina') IS NULL THEN CREATE SCHEMA pub_obshtina; END IF; END $$;
COMMENT ON SCHEMA pub_obshtina IS 'Моята община, слой за показване: действащите наблюдения по община и състоянието на четенията.';

CREATE TABLE pub_obshtina.point (
  indicator         text NOT NULL,
  municipality_code text NOT NULL,
  bucket            text NOT NULL,
  sub               text NOT NULL,
  dataset           text NOT NULL,
  period_start      date,
  period_end        date NOT NULL,
  value             numeric,
  weight            numeric,
  label             text,
  url               text NOT NULL,
  note              text,
  CONSTRAINT point_pk PRIMARY KEY (indicator, municipality_code, bucket, sub),
  CONSTRAINT point_municipality_fk FOREIGN KEY (municipality_code) REFERENCES pub.municipality (municipality_code) DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX point_municipality_idx ON pub_obshtina.point (municipality_code, indicator);
COMMENT ON TABLE pub_obshtina.point IS 'Стойностите по община, показател и период, както ги дава източникът.';

CREATE TABLE pub_obshtina.source_state (
  indicator text NOT NULL,
  dataset   text NOT NULL,
  last_read timestamptz,
  last_ok   timestamptz,
  status    text NOT NULL,
  rows      integer,
  as_of     date,
  CONSTRAINT source_state_pk PRIMARY KEY (indicator),
  CONSTRAINT source_state_status_ck CHECK (status IN ('ok', 'held', 'invalid', 'none'))
);
COMMENT ON TABLE pub_obshtina.source_state IS 'Последното четене на всеки показател от инструмента му: успешно, задържано, неуспешно или още не четено.';
