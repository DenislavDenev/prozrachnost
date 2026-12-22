-- The serving layer of Администрация и ЗДОИ: the finished tables its pages read, and nothing else do they read.
-- It is filled only by a publication (db/publish/*.sql through pipeline.publish()) and points only to pub.*.
DO $$ BEGIN IF to_regnamespace('pub_administracia') IS NULL THEN CREATE SCHEMA pub_administracia; END IF; END $$;
COMMENT ON SCHEMA pub_administracia IS 'Администрация и ЗДОИ, слой за показване.';

CREATE TABLE pub_administracia.request (
  app_id      integer NOT NULL,
  institution text NOT NULL,
  kind        text NOT NULL,
  status      text NOT NULL,
  submitted   date NOT NULL,
  deadline    date,
  decided     date,
  outcome     text,
  reason      text,
  extended    boolean NOT NULL,
  documents   integer,
  detailed    boolean NOT NULL,
  CONSTRAINT request_pk PRIMARY KEY (app_id)
);
CREATE INDEX request_institution_idx ON pub_administracia.request (institution, submitted);

CREATE TABLE pub_administracia.institution (
  institution    text NOT NULL,
  eik            text,
  municipality_code text,
  total          integer,
  person         integer,
  legal          integer,
  approved       integer,
  partial        integer,
  refused        integer,
  no_info        integer,
  no_decision    integer,
  forwarded      integer,
  not_considered integer,
  open           integer,
  CONSTRAINT institution_pk PRIMARY KEY (institution),
  CONSTRAINT institution_municipality_fk FOREIGN KEY (municipality_code) REFERENCES pub.municipality (municipality_code) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE pub_administracia.counter (
  read_on  date NOT NULL,
  filed    integer NOT NULL,
  users    integer NOT NULL,
  subjects integer NOT NULL,
  overdue  integer NOT NULL,
  CONSTRAINT counter_pk PRIMARY KEY (read_on)
);

CREATE TABLE pub_administracia.structure (
  category      text NOT NULL,
  row_key       text NOT NULL,
  name          text NOT NULL,
  iisda_id      integer,
  eik           text,
  district      text,
  municipality_code text,
  staff_total   numeric(10,2),
  staff_civil   numeric(10,2),
  staff_labour  numeric(10,2),
  vacant_total  numeric(10,2),
  vacant_civil  numeric(10,2),
  vacant_labour numeric(10,2),
  read_on       date NOT NULL,
  CONSTRAINT structure_pk PRIMARY KEY (category, row_key),
  CONSTRAINT structure_municipality_fk FOREIGN KEY (municipality_code) REFERENCES pub.municipality (municipality_code) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE pub_administracia.complaint (
  year          integer NOT NULL,
  applicant     text NOT NULL,
  body_category text NOT NULL,
  body          text NOT NULL,
  right_area    text NOT NULL,
  state         text NOT NULL,
  n             integer NOT NULL,
  CONSTRAINT complaint_pk PRIMARY KEY (year, applicant, body_category, body, right_area, state)
);

CREATE TABLE pub_administracia.source_state (
  source    text NOT NULL,
  last_read timestamptz NOT NULL,
  last_ok   timestamptz,
  status    text NOT NULL,
  error     text,
  rows      integer,
  CONSTRAINT source_state_pk PRIMARY KEY (source)
);

CREATE TABLE pub_administracia.source_problem (
  source    text NOT NULL,
  ref       text NOT NULL,
  status    text NOT NULL,
  error     text,
  last_read timestamptz NOT NULL,
  CONSTRAINT source_problem_pk PRIMARY KEY (source, ref)
);

COMMENT ON TABLE pub_administracia.request IS 'Заявление по ЗДОИ: институция, дати, срок и статус. Без текст.';
COMMENT ON TABLE pub_administracia.institution IS 'Заявленията по институции според статистиката на платформата.';
COMMENT ON TABLE pub_administracia.counter IS 'Броячите на платформата.';
COMMENT ON TABLE pub_administracia.structure IS 'Административни структури с щат и незаети бройки.';
COMMENT ON TABLE pub_administracia.complaint IS 'Жалби до Омбудсмана по година, орган, право и състояние.';
COMMENT ON TABLE pub_administracia.source_state IS 'Последното четене на всеки източник.';
COMMENT ON TABLE pub_administracia.source_problem IS 'Ресурси със задържан или отхвърлен последен прочит.';

-- The web role reads the serving layer only.
DO $$ BEGIN
  IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'administracia_web') THEN
    GRANT USAGE ON SCHEMA pub_administracia TO administracia_web;
    GRANT SELECT ON ALL TABLES IN SCHEMA pub_administracia TO administracia_web;
    ALTER DEFAULT PRIVILEGES IN SCHEMA pub_administracia GRANT SELECT ON TABLES TO administracia_web;
  END IF;
END $$;
