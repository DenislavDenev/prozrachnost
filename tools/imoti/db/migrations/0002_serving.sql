-- The serving layer of Имоти: the finished tables its pages read. Filled only by a publication.
DO $$ BEGIN IF to_regnamespace('pub_imoti') IS NULL THEN CREATE SCHEMA pub_imoti; END IF; END $$;
COMMENT ON SCHEMA pub_imoti IS 'Имоти, слой за показване.';

CREATE TABLE pub_imoti.act_type (
  act_type_id text NOT NULL,
  act_name    text NOT NULL,
  CONSTRAINT act_type_pk PRIMARY KEY (act_type_id)
);

CREATE TABLE pub_imoti.month (
  month              date NOT NULL,
  resource_uri       text NOT NULL,
  has_data           boolean NOT NULL,
  documents          integer,
  in_month           integer,
  other_month        integer,
  no_date            integer,
  multi_municipality integer,
  no_municipality    integer,
  identical          integer,
  CONSTRAINT month_pk PRIMARY KEY (month)
);

CREATE TABLE pub_imoti.act_count (
  month       date NOT NULL,
  act_type_id text NOT NULL,
  kinds       smallint NOT NULL,
  n           integer NOT NULL,
  CONSTRAINT act_count_pk PRIMARY KEY (month, act_type_id, kinds),
  CONSTRAINT act_count_month_fk FOREIGN KEY (month) REFERENCES pub_imoti.month (month) DEFERRABLE INITIALLY DEFERRED,
  CONSTRAINT act_count_type_fk FOREIGN KEY (act_type_id) REFERENCES pub_imoti.act_type (act_type_id) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE pub_imoti.place_count (
  month             date NOT NULL,
  municipality_code text NOT NULL,
  act_type_id       text NOT NULL,
  kinds             smallint NOT NULL,
  n                 integer NOT NULL,
  CONSTRAINT place_count_pk PRIMARY KEY (month, municipality_code, act_type_id, kinds),
  CONSTRAINT place_count_month_fk FOREIGN KEY (month) REFERENCES pub_imoti.month (month) DEFERRABLE INITIALLY DEFERRED,
  CONSTRAINT place_count_municipality_fk FOREIGN KEY (municipality_code) REFERENCES pub.municipality (municipality_code) DEFERRABLE INITIALLY DEFERRED,
  CONSTRAINT place_count_type_fk FOREIGN KEY (act_type_id) REFERENCES pub_imoti.act_type (act_type_id) DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX place_count_place_idx ON pub_imoti.place_count (municipality_code);

CREATE TABLE pub_imoti.forced_sale (
  id                integer NOT NULL,
  kind              text NOT NULL,
  area_m2           numeric,
  price             numeric(20,2) NOT NULL,
  currency          text NOT NULL,
  settlement        text,
  municipality_code text,
  court             text NOT NULL,
  term_from         date NOT NULL,
  term_to           date NOT NULL,
  announce_at       timestamptz,
  published_at      timestamptz NOT NULL,
  first_seen_at     timestamptz NOT NULL,
  gone_at           timestamptz,
  CONSTRAINT forced_sale_pk PRIMARY KEY (id),
  CONSTRAINT forced_sale_municipality_fk FOREIGN KEY (municipality_code) REFERENCES pub.municipality (municipality_code) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE pub_imoti.source_state (
  source    text NOT NULL,
  last_read timestamptz NOT NULL,
  last_ok   timestamptz,
  status    text NOT NULL,
  error     text,
  rows      integer,
  CONSTRAINT source_state_pk PRIMARY KEY (source)
);

CREATE TABLE pub_imoti.source_problem (
  source    text NOT NULL,
  ref       text NOT NULL,
  status    text NOT NULL,
  error     text,
  last_read timestamptz NOT NULL,
  CONSTRAINT source_problem_pk PRIMARY KEY (source, ref)
);

COMMENT ON TABLE pub_imoti.act_type IS 'Видовете актове.';
COMMENT ON TABLE pub_imoti.month IS 'Месеците на регистъра.';
COMMENT ON TABLE pub_imoti.act_count IS 'Актовете по месец, вид и видове имоти за страната.';
COMMENT ON TABLE pub_imoti.place_count IS 'Актовете по месец, община, вид и видове имоти.';
COMMENT ON TABLE pub_imoti.forced_sale IS 'Публичните продажби на ЧСИ.';
COMMENT ON TABLE pub_imoti.source_state IS 'Последното четене на всеки източник.';
COMMENT ON TABLE pub_imoti.source_problem IS 'Ресурси със задържан или отхвърлен последен прочит.';

-- The web role reads the serving layer only.
DO $$ BEGIN
  IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'imoti_web') THEN
    GRANT USAGE ON SCHEMA pub_imoti TO imoti_web;
    GRANT SELECT ON ALL TABLES IN SCHEMA pub_imoti TO imoti_web;
    ALTER DEFAULT PRIVILEGES IN SCHEMA pub_imoti GRANT SELECT ON TABLES TO imoti_web;
  END IF;
END $$;
