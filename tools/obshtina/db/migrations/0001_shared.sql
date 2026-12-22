-- Моята община in the shared database: the landing zone obshtina_src and the clean table obshtina.observation.
-- The tool reads the serving layers of the other tools (pub_<slug>), never their clean or landing tables, and keeps
-- what it read with its history. So a tool that is down or shrinks does not erase what was already shown.
DO $$ BEGIN
  IF to_regnamespace('obshtina_src') IS NULL THEN CREATE SCHEMA obshtina_src; END IF;
  IF to_regnamespace('obshtina') IS NULL THEN CREATE SCHEMA obshtina; END IF;
END $$;
COMMENT ON SCHEMA obshtina_src IS 'Моята община, приемна зона: редовете, прочетени от слоевете за показване на другите инструменти.';
COMMENT ON SCHEMA obshtina IS 'Моята община: наблюденията по община с тяхната история.';

CREATE TABLE obshtina_src.row (
  load_id           bigint NOT NULL,
  municipality_code text NOT NULL,
  bucket            text NOT NULL,
  sub               text NOT NULL,
  period_start      date,
  period_end        date NOT NULL,
  value             numeric,
  weight            numeric,
  label             text,
  url               text NOT NULL,
  note              text,
  CONSTRAINT row_pk PRIMARY KEY (load_id, municipality_code, bucket, sub),
  CONSTRAINT row_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE obshtina_src.row IS 'Редовете на едно четене на един показател: община, период (bucket), позиция (sub), стойност.';

CREATE TABLE obshtina.observation (
  observation_id    bigint GENERATED ALWAYS AS IDENTITY,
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
  load_id           bigint NOT NULL,
  first_seen_at     timestamptz NOT NULL DEFAULT now(),
  superseded_at     timestamptz,
  CONSTRAINT observation_pk PRIMARY KEY (observation_id),
  CONSTRAINT observation_municipality_fk FOREIGN KEY (municipality_code) REFERENCES core.municipality (municipality_code),
  CONSTRAINT observation_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
CREATE UNIQUE INDEX observation_current_uq ON obshtina.observation (indicator, municipality_code, bucket, sub) WHERE superseded_at IS NULL;
CREATE INDEX observation_load_idx ON obshtina.observation (load_id);
COMMENT ON TABLE obshtina.observation IS 'Едно наблюдение: показател, община, период и стойност, с набора, от който идва. Променена или изчезнала стойност получава superseded_at.';
COMMENT ON COLUMN obshtina.observation.bucket IS 'Постоянният ключ на периода (година, тримесечие, дата, избори, запис). Празен за моментна снимка.';
COMMENT ON COLUMN obshtina.observation.weight IS 'Тежестта за средна стойност по области и за страната (явили се, гласоподаватели). NULL, когато не се осреднява.';
COMMENT ON COLUMN obshtina.observation.url IS 'Адрес в инструмента източник (относителен) или на самия документ (абсолютен).';
