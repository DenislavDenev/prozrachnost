-- The serving layer of Здравни пари: the finished tables its pages read, and nothing else do they read.
-- It is filled only by a publication (db/publish/*.sql through pipeline.publish()) and points only to pub.*.
-- All amounts are in euro; before 2026 the source wrote leva (the *_original columns keep them).
DO $$ BEGIN IF to_regnamespace('pub_zdrave') IS NULL THEN CREATE SCHEMA pub_zdrave; END IF; END $$;
COMMENT ON SCHEMA pub_zdrave IS 'Здравни пари, слой за показване.';

CREATE TABLE pub_zdrave.report (
  category       text NOT NULL,
  as_of          date NOT NULL,
  year           integer NOT NULL,
  form           text NOT NULL,
  currency       text NOT NULL,
  url            text NOT NULL,
  total_eur      numeric NOT NULL,
  month_eur      numeric,
  stated_count   integer,
  hospitals      integer NOT NULL,
  notes          text[] NOT NULL,
  CONSTRAINT report_pk PRIMARY KEY (category, as_of)
);
COMMENT ON TABLE pub_zdrave.report IS 'Всеки отчет на НЗОК по вид плащане и дата, с общата му сума и бележките за него.';

CREATE TABLE pub_zdrave.year_total (
  category       text NOT NULL,
  year           integer NOT NULL,
  reg_no         text NOT NULL,
  oblast_code    text NOT NULL,
  as_of          date NOT NULL,
  amount_eur     numeric NOT NULL,
  amount_original numeric NOT NULL,
  currency       text NOT NULL,
  previous_eur   numeric,
  CONSTRAINT year_total_pk PRIMARY KEY (category, year, reg_no),
  CONSTRAINT year_total_oblast_fk FOREIGN KEY (oblast_code) REFERENCES pub.oblast (oblast_code) DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX year_total_hospital_idx ON pub_zdrave.year_total (reg_no);
COMMENT ON TABLE pub_zdrave.year_total IS 'Изплатеното на лечебно заведение за година: от най-новия отчет за годината.';
COMMENT ON COLUMN pub_zdrave.year_total.previous_eur IS 'Същият период на предходната година, от отчета към същия месец. NULL, когато такъв отчет или ред няма.';

CREATE TABLE pub_zdrave.month (
  category   text NOT NULL,
  month      date NOT NULL,
  reg_no     text NOT NULL,
  amount_eur numeric NOT NULL,
  as_of      date NOT NULL,
  CONSTRAINT month_pk PRIMARY KEY (category, month, reg_no)
);
CREATE INDEX month_hospital_idx ON pub_zdrave.month (reg_no, month);
COMMENT ON TABLE pub_zdrave.month IS 'Изплатеното за един месец, по най-новия отчет, който дава този месец.';

CREATE TABLE pub_zdrave.hospital (
  reg_no      text NOT NULL,
  name        text NOT NULL,
  oblast_code text NOT NULL,
  numbered    boolean NOT NULL,
  first_year  integer NOT NULL,
  last_year   integer NOT NULL,
  CONSTRAINT hospital_pk PRIMARY KEY (reg_no),
  CONSTRAINT hospital_oblast_fk FOREIGN KEY (oblast_code) REFERENCES pub.oblast (oblast_code) DEFERRABLE INITIALLY DEFERRED
);
COMMENT ON TABLE pub_zdrave.hospital IS 'Лечебните заведения по рег. №, с последното им име и област.';

CREATE TABLE pub_zdrave.correction (
  category       text NOT NULL,
  month          date NOT NULL,
  reg_no         text NOT NULL,
  difference_eur numeric NOT NULL,
  CONSTRAINT correction_pk PRIMARY KEY (category, month, reg_no)
);
COMMENT ON TABLE pub_zdrave.correction IS 'Натрупаното за месеца минус натрупаното за предходния и минус сумата за месеца: поправка на НЗОК назад.';

CREATE TABLE pub_zdrave.sebra (
  day         date NOT NULL,
  code        text NOT NULL,
  description text NOT NULL,
  count       integer NOT NULL,
  amount_eur  numeric NOT NULL,
  CONSTRAINT sebra_pk PRIMARY KEY (day, code)
);
COMMENT ON TABLE pub_zdrave.sebra IS 'Плащанията на НЗОК в СЕБРА по ден и код за вид плащане.';

CREATE TABLE pub_zdrave.pls_file (
  effective date NOT NULL,
  url       text NOT NULL,
  products  integer NOT NULL,
  previous  date,
  CONSTRAINT pls_file_pk PRIMARY KEY (effective)
);
COMMENT ON TABLE pub_zdrave.pls_file IS 'Прочетените лекарствени списъци и предходният, с който всеки се сравнява.';

CREATE TABLE pub_zdrave.pls_change (
  effective date NOT NULL,
  change    text NOT NULL,
  key       text NOT NULL,
  atc       text NOT NULL,
  inn       text NOT NULL,
  product   text NOT NULL,
  form      text NOT NULL,
  strength  text NOT NULL,
  unit      text NOT NULL,
  pack      text NOT NULL,
  holder    text NOT NULL,
  CONSTRAINT pls_change_pk PRIMARY KEY (effective, change, key)
);
COMMENT ON TABLE pub_zdrave.pls_change IS 'Продуктите, които влизат в списъка или излизат от него спрямо предходния прочетен списък.';
COMMENT ON COLUMN pub_zdrave.pls_change.holder IS 'Притежателят на разрешението за употреба: дружество.';

CREATE TABLE pub_zdrave.source_state (
  source    text NOT NULL,
  last_read timestamptz NOT NULL,
  last_ok   timestamptz,
  status    text NOT NULL,
  error     text,
  rows      integer,
  CONSTRAINT source_state_pk PRIMARY KEY (source)
);

CREATE TABLE pub_zdrave.source_problem (
  source    text NOT NULL,
  ref       text NOT NULL,
  status    text NOT NULL,
  error     text,
  last_read timestamptz NOT NULL,
  CONSTRAINT source_problem_pk PRIMARY KEY (source, ref)
);

-- The web role reads the serving layer only.
DO $$ BEGIN
  IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'zdrave_web') THEN
    GRANT USAGE ON SCHEMA pub_zdrave TO zdrave_web;
    GRANT SELECT ON ALL TABLES IN SCHEMA pub_zdrave TO zdrave_web;
    ALTER DEFAULT PRIVILEGES IN SCHEMA pub_zdrave GRANT SELECT ON TABLES TO zdrave_web;
  END IF;
END $$;
