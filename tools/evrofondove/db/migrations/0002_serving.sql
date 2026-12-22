-- The serving layer of Еврофондове: the finished tables its pages read, and nothing else do they read.
-- It is filled only by a publication (db/publish/*.sql through pipeline.publish()) and points only to pub.*.
DO $$ BEGIN IF to_regnamespace('pub_evrofondove') IS NULL THEN CREATE SCHEMA pub_evrofondove; END IF; END $$;
COMMENT ON SCHEMA pub_evrofondove IS 'Еврофондове, слой за показване.';

CREATE TABLE pub_evrofondove.programme (
  programme_id     bigint NOT NULL,
  name             text NOT NULL,
  period_name      text NOT NULL,
  projects         integer NOT NULL,
  contracts        integer NOT NULL,
  total_eur        numeric,
  paid_eur         numeric,
  source_projects  integer,
  source_total_eur numeric,
  source_paid_eur  numeric,
  diff_projects    integer NOT NULL,
  diff_total_eur   numeric NOT NULL,
  diff_paid_eur    numeric NOT NULL,
  read_at          timestamptz NOT NULL,
  CONSTRAINT programme_pk PRIMARY KEY (programme_id)
);
CREATE TABLE pub_evrofondove.project (
  programme_id  bigint NOT NULL,
  project_id    text NOT NULL,
  name          text,
  description   text,
  fund          text,
  status        text,
  start_date    date,
  end_date      date,
  months        integer,
  total_eur     numeric NOT NULL,
  paid_eur      numeric,
  own_eur       numeric,
  kind          text NOT NULL,
  eik           text,
  org_name      text,
  places        text NOT NULL,
  CONSTRAINT project_pk PRIMARY KEY (programme_id, project_id),
  CONSTRAINT project_programme_fk FOREIGN KEY (programme_id) REFERENCES pub_evrofondove.programme (programme_id) DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX project_eik_idx ON pub_evrofondove.project (eik);
CREATE INDEX project_total_idx ON pub_evrofondove.project (programme_id, total_eur DESC);
CREATE INDEX project_id_idx ON pub_evrofondove.project (project_id);

CREATE TABLE pub_evrofondove.project_place (
  programme_id      bigint NOT NULL,
  project_id        text NOT NULL,
  n                 integer NOT NULL,
  oblast_code       text NOT NULL,
  municipality_code text,
  CONSTRAINT project_place_pk PRIMARY KEY (programme_id, project_id, n),
  CONSTRAINT project_place_oblast_fk FOREIGN KEY (oblast_code) REFERENCES pub.oblast (oblast_code) DEFERRABLE INITIALLY DEFERRED,
  CONSTRAINT project_place_municipality_fk FOREIGN KEY (municipality_code) REFERENCES pub.municipality (municipality_code) DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX project_place_municipality_idx ON pub_evrofondove.project_place (municipality_code);

CREATE TABLE pub_evrofondove.partner (
  programme_id bigint NOT NULL,
  project_id   text NOT NULL,
  n            integer NOT NULL,
  kind         text NOT NULL,
  eik          text,
  org_name     text,
  CONSTRAINT partner_pk PRIMARY KEY (programme_id, project_id, n)
);
CREATE TABLE pub_evrofondove.contract (
  programme_id bigint NOT NULL,
  contract_id  text NOT NULL,
  occurrence   integer NOT NULL,
  project_id   text NOT NULL,
  signed_on    date,
  amount_eur   numeric NOT NULL,
  description  text,
  kind         text NOT NULL,
  eik          text,
  org_name     text,
  CONSTRAINT contract_pk PRIMARY KEY (programme_id, contract_id, occurrence)
);
CREATE INDEX contract_project_idx ON pub_evrofondove.contract (project_id);
CREATE INDEX contract_eik_idx ON pub_evrofondove.contract (eik);

CREATE TABLE pub_evrofondove.contract_sub (
  programme_id bigint NOT NULL,
  contract_id  text NOT NULL,
  occurrence   integer NOT NULL,
  n            integer NOT NULL,
  kind         text NOT NULL,
  eik          text,
  org_name     text,
  CONSTRAINT contract_sub_pk PRIMARY KEY (programme_id, contract_id, occurrence, n)
);
CREATE INDEX contract_sub_eik_idx ON pub_evrofondove.contract_sub (eik);

-- One row per organisation with a valid EIK: in the three roles. NULL means it has no such role.
CREATE TABLE pub_evrofondove.org (
  eik            text NOT NULL,
  org_name       text NOT NULL,
  projects       integer,
  total_eur      numeric,
  paid_eur       numeric,
  contracts      integer,
  contract_eur   numeric,
  sub_contracts  integer,
  CONSTRAINT org_pk PRIMARY KEY (eik)
);
CREATE TABLE pub_evrofondove.pair (
  buyer_eik    text NOT NULL,
  supplier_eik text NOT NULL,
  contracts    integer NOT NULL,
  amount_eur   numeric NOT NULL,
  CONSTRAINT pair_pk PRIMARY KEY (buyer_eik, supplier_eik)
);
CREATE INDEX pair_supplier_idx ON pub_evrofondove.pair (supplier_eik);

CREATE TABLE pub_evrofondove.source_state (
  source    text NOT NULL,
  last_read timestamptz,
  last_ok   timestamptz,
  status    text,
  error     text,
  rows      integer,
  CONSTRAINT source_state_pk PRIMARY KEY (source)
);
CREATE TABLE pub_evrofondove.source_problem (
  source    text NOT NULL,
  ref       text NOT NULL,
  status    text NOT NULL,
  error     text,
  last_read timestamptz NOT NULL,
  CONSTRAINT source_problem_pk PRIMARY KEY (source, ref)
);

COMMENT ON TABLE pub_evrofondove.programme IS 'Програмите с прочетени проекти и собствените общи редове на ИСУН.';
COMMENT ON TABLE pub_evrofondove.project IS 'Проектите: стойност и реално изплатено в евро.';
COMMENT ON TABLE pub_evrofondove.project_place IS 'Областите и общините на изпълнение на проект.';
COMMENT ON TABLE pub_evrofondove.partner IS 'Партньорите по проект.';
COMMENT ON TABLE pub_evrofondove.contract IS 'Договорите с изпълнители.';
COMMENT ON TABLE pub_evrofondove.contract_sub IS 'Подизпълнителите по договор.';
COMMENT ON TABLE pub_evrofondove.org IS 'Организациите с валиден ЕИК: като бенефициент, изпълнител и подизпълнител.';
COMMENT ON TABLE pub_evrofondove.pair IS 'Двойки бенефициент и изпълнител с брой договори.';
COMMENT ON TABLE pub_evrofondove.source_state IS 'Последното четене.';
COMMENT ON TABLE pub_evrofondove.source_problem IS 'Програми със задържан или отхвърлен последен прочит.';

-- The web role reads the serving layer only.
DO $$ BEGIN
  IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'evrofondove_web') THEN
    GRANT USAGE ON SCHEMA pub_evrofondove TO evrofondove_web;
    GRANT SELECT ON ALL TABLES IN SCHEMA pub_evrofondove TO evrofondove_web;
    ALTER DEFAULT PRIVILEGES IN SCHEMA pub_evrofondove GRANT SELECT ON TABLES TO evrofondove_web;
  END IF;
END $$;
