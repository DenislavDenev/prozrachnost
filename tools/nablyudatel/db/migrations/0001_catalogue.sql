-- Наблюдател: the catalogue of data.egov.bg in the shared database (the archive itself has no tables of its own).
-- nablyudatel_src holds what a sweep brought that was new, nablyudatel the current picture and its history.
-- Nothing is deleted: a data set, resource or organisation that disappears gets gone_at, after a second read.
DO $$ BEGIN
  IF to_regnamespace('nablyudatel_src') IS NULL THEN CREATE SCHEMA nablyudatel_src; END IF;
  IF to_regnamespace('nablyudatel') IS NULL THEN CREATE SCHEMA nablyudatel; END IF;
END $$;
COMMENT ON SCHEMA nablyudatel_src IS 'Наблюдател, приемна зона: новото и промененото от всеки обход на data.egov.bg.';
COMMENT ON SCHEMA nablyudatel IS 'Наблюдател: каталогът на data.egov.bg, историята му и свежестта на инструментите.';

CREATE TABLE nablyudatel_src.portal_dataset (
  load_id     bigint NOT NULL,
  uri         text NOT NULL,
  org_id      integer NOT NULL,
  name        text NOT NULL,
  category_id integer,
  terms_id    integer,
  version     text,
  reported    boolean NOT NULL,
  created_at  timestamptz,
  updated_at  timestamptz,
  n_resources integer NOT NULL,
  CONSTRAINT portal_dataset_pk PRIMARY KEY (load_id, uri),
  CONSTRAINT portal_dataset_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE nablyudatel_src.portal_dataset IS 'Набор от listDatasets (без имена и имейли на автори), когато е нов или променен.';

CREATE TABLE nablyudatel_src.portal_resource (
  load_id     bigint NOT NULL,
  uri         text NOT NULL,
  dataset_uri text NOT NULL,
  name        text NOT NULL,
  version     text,
  created_at  timestamptz,
  updated_at  timestamptz,
  CONSTRAINT portal_resource_pk PRIMARY KEY (load_id, uri),
  CONSTRAINT portal_resource_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE nablyudatel_src.portal_resource IS 'Ресурс от listDatasets, когато е нов или променен.';

CREATE TABLE nablyudatel.sweep (
  sweep_id      bigint GENERATED ALWAYS AS IDENTITY,
  read_at       timestamptz NOT NULL,
  status        text NOT NULL,
  orgs          integer NOT NULL,
  datasets      integer NOT NULL,
  resources     integer NOT NULL,
  total_records integer NOT NULL,
  reason        text,
  load_id       bigint,
  CONSTRAINT sweep_pk PRIMARY KEY (sweep_id),
  CONSTRAINT sweep_status_ck CHECK (status IN ('loaded', 'confirmed', 'held')),
  CONSTRAINT sweep_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE nablyudatel.sweep IS 'Всеки пълен обход на каталога: брой и дали е приет или задържан заради спад.';

CREATE TABLE nablyudatel.org (
  org_id        integer NOT NULL,
  uri           text,
  name          text NOT NULL,
  active        boolean NOT NULL,
  declared      integer,
  first_seen_at timestamptz NOT NULL,
  last_seen_at  timestamptz NOT NULL,
  missing_since timestamptz,
  gone_at       timestamptz,
  CONSTRAINT org_pk PRIMARY KEY (org_id)
);
COMMENT ON TABLE nablyudatel.org IS 'Организация в data.egov.bg (номерът е на портала, не ЕИК).';

CREATE TABLE nablyudatel.dataset (
  uri           text NOT NULL,
  org_id        integer NOT NULL,
  name          text NOT NULL,
  category_id   integer,
  terms_id      integer,
  version       text,
  reported      boolean NOT NULL,
  created_at    timestamptz,
  updated_at    timestamptz,
  n_resources   integer NOT NULL,
  first_seen_at timestamptz NOT NULL,
  last_seen_at  timestamptz NOT NULL,
  missing_since timestamptz,
  gone_at       timestamptz,
  CONSTRAINT dataset_pk PRIMARY KEY (uri),
  CONSTRAINT dataset_org_fk FOREIGN KEY (org_id) REFERENCES nablyudatel.org (org_id)
);
COMMENT ON TABLE nablyudatel.dataset IS 'Набор от данни в data.egov.bg, с кога е видян за пръв и последен път и кога е изчезнал.';

CREATE TABLE nablyudatel.resource (
  uri           text NOT NULL,
  dataset_uri   text NOT NULL,
  name          text NOT NULL,
  version       text,
  created_at    timestamptz,
  updated_at    timestamptz,
  first_seen_at timestamptz NOT NULL,
  last_seen_at  timestamptz NOT NULL,
  missing_since timestamptz,
  gone_at       timestamptz,
  CONSTRAINT resource_pk PRIMARY KEY (uri),
  CONSTRAINT resource_dataset_fk FOREIGN KEY (dataset_uri) REFERENCES nablyudatel.dataset (uri)
);
CREATE INDEX resource_dataset_idx ON nablyudatel.resource (dataset_uri);
COMMENT ON TABLE nablyudatel.resource IS 'Ресурс (файл) на набор: датите му са основата за ритъма на обновяване.';

CREATE TABLE nablyudatel.event (
  event_id     bigint GENERATED ALWAYS AS IDENTITY,
  at           timestamptz NOT NULL,
  kind         text NOT NULL,
  dataset_uri  text NOT NULL,
  resource_uri text,
  was          text,
  now          text,
  CONSTRAINT event_pk PRIMARY KEY (event_id),
  CONSTRAINT event_kind_ck CHECK (kind IN ('new', 'gone', 'back', 'rewritten', 'resource-gone'))
);
CREATE INDEX event_at_idx ON nablyudatel.event (at);
COMMENT ON TABLE nablyudatel.event IS 'Дневник на каталога: нов, изчезнал, върнат набор, пренаписан или махнат ресурс.';

CREATE TABLE nablyudatel.used (
  dataset_uri text NOT NULL,
  label       text NOT NULL,
  CONSTRAINT used_pk PRIMARY KEY (dataset_uri)
);
COMMENT ON TABLE nablyudatel.used IS 'Наборите, които инструментите на Прозрачност ползват (списъкът на архива).';

CREATE TABLE nablyudatel.copy (
  resource_uri text NOT NULL,
  versions     integer NOT NULL,
  last_at      timestamptz NOT NULL,
  CONSTRAINT copy_pk PRIMARY KEY (resource_uri)
);
COMMENT ON TABLE nablyudatel.copy IS 'Колко различни съдържания на ресурса пази архивът и кога е последното.';

CREATE TABLE nablyudatel.tool_source (
  slug       text NOT NULL,
  source     text NOT NULL,
  label      text NOT NULL,
  status     text NOT NULL,
  last_ok    timestamptz,
  row_count  bigint,
  url        text,
  error      text,
  fetched_at timestamptz NOT NULL,
  gone_at    timestamptz,
  CONSTRAINT tool_source_pk PRIMARY KEY (slug, source)
);
COMMENT ON TABLE nablyudatel.tool_source IS 'Последният прочетен /sources.json на всеки инструмент.';

-- The rhythm of a data set: the days on which a resource of it was added or changed (Sofia time), and the median gap
-- between them. Resources that left the portal still count: they were publications.
CREATE VIEW nablyudatel.cadence AS
WITH days AS (
  SELECT DISTINCT r.dataset_uri, (v.t AT TIME ZONE 'Europe/Sofia')::date AS day
  FROM nablyudatel.resource r CROSS JOIN LATERAL (VALUES (r.created_at), (r.updated_at)) v(t) WHERE v.t IS NOT NULL
), gaps AS (
  SELECT dataset_uri, day, day - lag(day) OVER (PARTITION BY dataset_uri ORDER BY day) AS gap FROM days
)
SELECT dataset_uri, count(*)::int AS updates,
       (percentile_cont(0.5) WITHIN GROUP (ORDER BY gap))::numeric(8, 1) AS median_days, max(day) AS last_update
FROM gaps GROUP BY dataset_uri;
COMMENT ON VIEW nablyudatel.cadence IS 'Ритъмът на всеки набор: дни с обновяване, медианата между тях и последният ден.';
