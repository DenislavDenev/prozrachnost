-- The serving layer of Правосъдие: the finished tables its pages read, and nothing else do they read.
-- It is filled only by a publication (db/publish/*.sql through pipeline.publish()) and points only to pub.*.
DO $$ BEGIN IF to_regnamespace('pub_pravosadie') IS NULL THEN CREATE SCHEMA pub_pravosadie; END IF; END $$;
COMMENT ON SCHEMA pub_pravosadie IS 'Правосъдие, слой за показване.';

CREATE TABLE pub_pravosadie.court (
  court_code text NOT NULL, kind text NOT NULL, title text NOT NULL, oblast_code text NOT NULL,
  CONSTRAINT court_pk PRIMARY KEY (court_code),
  CONSTRAINT court_oblast_fk FOREIGN KEY (oblast_code) REFERENCES pub.oblast (oblast_code) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE pub_pravosadie.court_year (
  court_code text NOT NULL, year integer NOT NULL,
  judges numeric, received numeric, for_review numeric, finished numeric, within_3m numeric, pending_end numeric,
  man_months numeric, load_received numeric, load_review numeric, load_finished numeric,
  actual_received numeric, actual_review numeric, actual_finished numeric,
  CONSTRAINT court_year_pk PRIMARY KEY (court_code, year),
  CONSTRAINT court_year_court_fk FOREIGN KEY (court_code) REFERENCES pub_pravosadie.court (court_code) DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX court_year_year_idx ON pub_pravosadie.court_year (year);

CREATE TABLE pub_pravosadie.movement (
  court_code text NOT NULL, year integer NOT NULL, category text NOT NULL,
  pending_start numeric, received numeric, total numeric, finished numeric, within_3m numeric, pending_end numeric,
  consistent boolean NOT NULL,
  CONSTRAINT movement_pk PRIMARY KEY (court_code, year, category),
  CONSTRAINT movement_court_fk FOREIGN KEY (court_code) REFERENCES pub_pravosadie.court (court_code) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE pub_pravosadie.national (
  grp text NOT NULL, indicator text NOT NULL, year integer NOT NULL, value numeric, year_file integer NOT NULL,
  sum_ok boolean NOT NULL, revised boolean NOT NULL,
  CONSTRAINT national_pk PRIMARY KEY (grp, indicator, year)
);

CREATE TABLE pub_pravosadie.prosecution (
  report integer NOT NULL, indicator text NOT NULL, year integer NOT NULL, value numeric, share numeric,
  footnote boolean NOT NULL, mismatch boolean NOT NULL, report_year integer NOT NULL, revised boolean NOT NULL,
  n integer NOT NULL,
  CONSTRAINT prosecution_pk PRIMARY KEY (report, indicator, year)
);

CREATE TABLE pub_pravosadie.file (
  year integer NOT NULL, table_no integer NOT NULL, url text NOT NULL, title text, kind text NOT NULL, error text,
  CONSTRAINT file_pk PRIMARY KEY (year, table_no)
);

CREATE TABLE pub_pravosadie.source_state (
  source text NOT NULL, last_read timestamptz NOT NULL, last_ok timestamptz, status text NOT NULL, error text,
  CONSTRAINT source_state_pk PRIMARY KEY (source)
);

CREATE TABLE pub_pravosadie.source_problem (
  source text NOT NULL, ref text NOT NULL, status text NOT NULL, error text, last_read timestamptz NOT NULL,
  CONSTRAINT source_problem_pk PRIMARY KEY (source, ref)
);

COMMENT ON TABLE pub_pravosadie.court IS 'Съдилищата.';
COMMENT ON TABLE pub_pravosadie.court_year IS 'Натовареност и срочност на всеки съд по години.';
COMMENT ON TABLE pub_pravosadie.movement IS 'Движението на делата по съдилища, вид дела и година.';
COMMENT ON TABLE pub_pravosadie.national IS 'Сравнителният отчет на ВСС: последната публикация за всяка година.';
COMMENT ON TABLE pub_pravosadie.prosecution IS 'Справките на прокуратурата: последната публикация за всяка година.';
COMMENT ON TABLE pub_pravosadie.file IS 'Файловете на ВСС с връзки и състояние.';
COMMENT ON TABLE pub_pravosadie.source_state IS 'Последното четене на всеки източник.';
COMMENT ON TABLE pub_pravosadie.source_problem IS 'Ресурси със задържан или отхвърлен последен прочит.';

-- The web role reads the serving layer only.
DO $$ BEGIN
  IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'pravosadie_web') THEN
    GRANT USAGE ON SCHEMA pub_pravosadie TO pravosadie_web;
    GRANT SELECT ON ALL TABLES IN SCHEMA pub_pravosadie TO pravosadie_web;
    ALTER DEFAULT PRIVILEGES IN SCHEMA pub_pravosadie GRANT SELECT ON TABLES TO pravosadie_web;
  END IF;
END $$;
