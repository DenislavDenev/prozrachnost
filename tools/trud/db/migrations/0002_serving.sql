-- The serving layer of Труд и пенсии: what its pages read, filled only by a publication (db/publish/*.sql).
DO $$ BEGIN IF to_regnamespace('pub_trud') IS NULL THEN CREATE SCHEMA pub_trud; END IF; END $$;
COMMENT ON SCHEMA pub_trud IS 'Труд и пенсии, слой за показване.';

CREATE TABLE pub_trud.unemployment (
  month       date NOT NULL,
  place       text NOT NULL,
  oblast_code text,
  registered  integer NOT NULL,
  delta       integer NOT NULL,
  hired       integer NOT NULL,
  youth       integer NOT NULL,
  long_term   integer NOT NULL,
  vacancies   integer NOT NULL,
  rate        numeric(6,2) NOT NULL,
  rate_delta  numeric(6,2) NOT NULL,
  mismatch    text NOT NULL,
  file_url    text NOT NULL,
  CONSTRAINT unemployment_pk PRIMARY KEY (month, place),
  CONSTRAINT unemployment_oblast_fk FOREIGN KEY (oblast_code) REFERENCES pub.oblast (oblast_code) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE pub_trud.noi (
  dataset          text NOT NULL,
  tp_no            integer NOT NULL,
  year             integer NOT NULL,
  tp_name          text NOT NULL,
  oblast_code      text,
  value            bigint,
  excludes_foreign boolean NOT NULL,
  CONSTRAINT noi_pk PRIMARY KEY (dataset, tp_no, year),
  CONSTRAINT noi_oblast_fk FOREIGN KEY (oblast_code) REFERENCES pub.oblast (oblast_code) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE pub_trud.wage (
  level       text NOT NULL,
  name        text NOT NULL,
  year        integer NOT NULL,
  nuts2_code  text NOT NULL,
  oblast_code text,
  wage_eur    integer,
  CONSTRAINT wage_pk PRIMARY KEY (level, name, year),
  CONSTRAINT wage_oblast_fk FOREIGN KEY (oblast_code) REFERENCES pub.oblast (oblast_code) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE pub_trud.source_state (
  source    text NOT NULL,
  last_read timestamptz NOT NULL,
  last_ok   timestamptz,
  status    text NOT NULL,
  error     text,
  rows      integer,
  CONSTRAINT source_state_pk PRIMARY KEY (source)
);

CREATE TABLE pub_trud.source_problem (
  source    text NOT NULL,
  ref       text NOT NULL,
  status    text NOT NULL,
  error     text,
  last_read timestamptz NOT NULL,
  CONSTRAINT source_problem_pk PRIMARY KEY (source, ref)
);
