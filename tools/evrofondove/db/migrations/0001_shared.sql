-- Еврофондове in the shared database: the landing zone evrofondove_src and the clean tables evrofondove.
-- The ledger (runs, files, loads, holds, changes, checks) is the shared schema ops; the places are core.*.
-- A correction never overwrites: the old row gets superseded_at and a new one is added; a record that left the
-- source gets gone_at. The landing zone keeps the latest accepted read of a programme (the raw files keep all).
-- Amounts are in euro, as ИСУН publishes them.
DO $$ BEGIN
  IF to_regnamespace('evrofondove_src') IS NULL THEN CREATE SCHEMA evrofondove_src; END IF;
  IF to_regnamespace('evrofondove') IS NULL THEN CREATE SCHEMA evrofondove; END IF;
END $$;
COMMENT ON SCHEMA evrofondove_src IS 'Еврофондове, приемна зона: последният приет прочит на всяка програма.';
COMMENT ON SCHEMA evrofondove IS 'Еврофондове: проекти, договори и участници от ИСУН, с история.';

CREATE TABLE evrofondove_src.project (
  load_id               bigint NOT NULL,
  project_id            text NOT NULL,
  beneficiary_entity_id text NOT NULL,
  fund                  text,
  start_date            date,
  end_date              date,
  decision_date         date,
  total_eur             numeric(20,2) NOT NULL,
  own_eur               numeric(20,2),
  paid_parts            numeric(20,2)[] NOT NULL,
  months                integer,
  name                  text,
  description           text,
  status                text,
  places                text[] NOT NULL,
  partner_ids           text[] NOT NULL,
  CONSTRAINT project_pk PRIMARY KEY (load_id, project_id),
  CONSTRAINT project_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
CREATE TABLE evrofondove_src.contract (
  load_id     bigint NOT NULL,
  contract_id text NOT NULL,
  occurrence  integer NOT NULL,
  project_id  text NOT NULL,
  entity_id   text NOT NULL,
  signed_on   date,
  start_date  date,
  end_date    date,
  amount_eur  numeric(20,2) NOT NULL,
  description text,
  sub_ids     text[] NOT NULL,
  CONSTRAINT contract_pk PRIMARY KEY (load_id, contract_id, occurrence),
  CONSTRAINT contract_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
CREATE TABLE evrofondove_src.entity (
  load_id      bigint NOT NULL,
  entity_id    text NOT NULL,
  kind         text NOT NULL CHECK (kind IN ('eik', 'person', 'other')),
  eik          text,
  name         text,
  city         text,
  municipality text,
  district     text,
  CONSTRAINT entity_pk PRIMARY KEY (load_id, entity_id),
  CONSTRAINT entity_named_ck CHECK (kind = 'eik' OR (eik IS NULL AND name IS NULL AND city IS NULL)),
  CONSTRAINT entity_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE evrofondove_src.project IS 'Проектите на една програма, както са в приетия прочит.';
COMMENT ON TABLE evrofondove_src.contract IS 'Договорите с изпълнители по проектите на една програма.';
COMMENT ON TABLE evrofondove_src.entity IS 'Участниците: само организация с валиден ЕИК има име и седалище.';

CREATE TABLE evrofondove.programme (
  programme_id     bigint NOT NULL,
  name             text NOT NULL,
  period_id        integer NOT NULL,
  period_name      text NOT NULL,
  source_projects  integer,
  source_total_eur numeric(20,2),
  source_paid_eur  numeric(20,2),
  -- ours minus the source's totals, when the source disagrees with itself and the difference is pinned in
  -- db/ref/differences.csv; the source's numbers stay as published
  diff_projects    integer NOT NULL DEFAULT 0,
  diff_total_eur   numeric(20,2) NOT NULL DEFAULT 0,
  diff_paid_eur    numeric(20,2) NOT NULL DEFAULT 0,
  read_at          timestamptz,
  gone_at          timestamptz,
  CONSTRAINT programme_pk PRIMARY KEY (programme_id)
);
COMMENT ON TABLE evrofondove.programme IS 'Програмите от criteria на ИСУН и собствените общи редове на ИСУН за тях (договорени проекти, стойност, платено).';

CREATE TABLE evrofondove.project (
  row_id                bigint GENERATED ALWAYS AS IDENTITY,
  programme_id          bigint NOT NULL,
  project_id            text NOT NULL,
  beneficiary_entity_id text NOT NULL,
  fund                  text,
  start_date            date,
  end_date              date,
  decision_date         date,
  total_eur             numeric(20,2) NOT NULL,
  own_eur               numeric(20,2),
  paid_parts            numeric(20,2)[] NOT NULL,
  months                integer,
  name                  text,
  description           text,
  status                text,
  places                text[] NOT NULL,
  partner_ids           text[] NOT NULL,
  load_id               bigint NOT NULL,
  first_seen_at         timestamptz NOT NULL,
  superseded_at         timestamptz,
  gone_at               timestamptz,
  CONSTRAINT project_pk PRIMARY KEY (row_id),
  CONSTRAINT project_programme_fk FOREIGN KEY (programme_id) REFERENCES evrofondove.programme (programme_id),
  CONSTRAINT project_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
CREATE UNIQUE INDEX project_current_uq ON evrofondove.project (programme_id, project_id) WHERE superseded_at IS NULL;
COMMENT ON TABLE evrofondove.project IS 'Проектите с история; действащият ред е без superseded_at и gone_at.';

CREATE TABLE evrofondove.contract (
  row_id        bigint GENERATED ALWAYS AS IDENTITY,
  programme_id  bigint NOT NULL,
  contract_id   text NOT NULL,
  occurrence    integer NOT NULL,
  project_id    text NOT NULL,
  entity_id     text NOT NULL,
  signed_on     date,
  start_date    date,
  end_date      date,
  amount_eur    numeric(20,2) NOT NULL,
  description   text,
  sub_ids       text[] NOT NULL,
  load_id       bigint NOT NULL,
  first_seen_at timestamptz NOT NULL,
  superseded_at timestamptz,
  gone_at       timestamptz,
  CONSTRAINT contract_pk PRIMARY KEY (row_id),
  CONSTRAINT contract_programme_fk FOREIGN KEY (programme_id) REFERENCES evrofondove.programme (programme_id),
  CONSTRAINT contract_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
CREATE UNIQUE INDEX contract_current_uq ON evrofondove.contract (programme_id, contract_id, occurrence) WHERE superseded_at IS NULL;
COMMENT ON TABLE evrofondove.contract IS 'Договорите с изпълнители с история. Номерът се повтаря в източника за различни изпълнители, затова има occurrence.';

CREATE TABLE evrofondove.entity (
  row_id        bigint GENERATED ALWAYS AS IDENTITY,
  programme_id  bigint NOT NULL,
  entity_id     text NOT NULL,
  kind          text NOT NULL CHECK (kind IN ('eik', 'person', 'other')),
  eik           text,
  name          text,
  city          text,
  municipality  text,
  district      text,
  load_id       bigint NOT NULL,
  first_seen_at timestamptz NOT NULL,
  superseded_at timestamptz,
  gone_at       timestamptz,
  CONSTRAINT entity_pk PRIMARY KEY (row_id),
  CONSTRAINT entity_named_ck CHECK (kind = 'eik' OR (eik IS NULL AND name IS NULL AND city IS NULL)),
  CONSTRAINT entity_programme_fk FOREIGN KEY (programme_id) REFERENCES evrofondove.programme (programme_id),
  CONSTRAINT entity_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
CREATE UNIQUE INDEX entity_current_uq ON evrofondove.entity (programme_id, entity_id) WHERE superseded_at IS NULL;
COMMENT ON TABLE evrofondove.entity IS 'Участниците по програма. Физически лица и неясни номера са без име и без номер.';

-- Derived from the places of the current projects; rebuilt with every accepted read of the programme.
CREATE TABLE evrofondove.project_place (
  programme_id      bigint NOT NULL,
  project_id        text NOT NULL,
  n                 integer NOT NULL,
  place             text NOT NULL,
  level             text NOT NULL CHECK (level IN ('country', 'macroregion', 'region', 'oblast', 'municipality', 'outside', 'other')),
  oblast_code       text,
  municipality_code text,
  CONSTRAINT project_place_pk PRIMARY KEY (programme_id, project_id, n),
  CONSTRAINT project_place_oblast_fk FOREIGN KEY (oblast_code) REFERENCES core.oblast (oblast_code),
  CONSTRAINT project_place_municipality_fk FOREIGN KEY (municipality_code) REFERENCES core.municipality (municipality_code)
);
COMMENT ON TABLE evrofondove.project_place IS 'Мястото на изпълнение на всеки проект, разчетено от текста на ИСУН.';

CREATE VIEW evrofondove.source_state AS
SELECT s.source, l.loaded_at AS last_read, ok.loaded_at AS last_ok, l.status, l.reason AS error, ok.rows
FROM ops.source s
LEFT JOIN LATERAL (SELECT loaded_at, status, reason FROM ops.load WHERE tool = s.tool AND source = s.source
                   ORDER BY load_id DESC LIMIT 1) l ON true
LEFT JOIN LATERAL (SELECT loaded_at, rows FROM ops.load WHERE tool = s.tool AND source = s.source
                   AND status IN ('loaded', 'confirmed', 'unchanged') ORDER BY load_id DESC LIMIT 1) ok ON true
WHERE s.tool = 'evrofondove';

CREATE VIEW evrofondove.source_problem AS
SELECT source, ref, status, reason AS error, loaded_at AS last_read
FROM (SELECT DISTINCT ON (source, ref) source, ref, status, reason, loaded_at FROM ops.load
      WHERE tool = 'evrofondove' ORDER BY source, ref, load_id DESC) x
WHERE status IN ('held', 'rejected');
