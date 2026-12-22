-- The serving layer of Наблюдател: the finished tables its pages read. It is filled only by a publication
-- (db/publish/*.sql through pipeline.publish()).
DO $$ BEGIN IF to_regnamespace('pub_nablyudatel') IS NULL THEN CREATE SCHEMA pub_nablyudatel; END IF; END $$;
COMMENT ON SCHEMA pub_nablyudatel IS 'Наблюдател, слой за показване.';

CREATE TABLE pub_nablyudatel.sweep (
  id            integer NOT NULL,
  read_at       timestamptz NOT NULL,
  first_read_at timestamptz NOT NULL,
  orgs          integer NOT NULL,
  datasets      integer NOT NULL,
  resources     integer NOT NULL,
  total_records integer NOT NULL,
  held_at       timestamptz,
  CONSTRAINT sweep_pk PRIMARY KEY (id)
);

CREATE TABLE pub_nablyudatel.org (
  org_id   integer NOT NULL,
  name     text NOT NULL,
  datasets integer NOT NULL,
  ok       integer NOT NULL,
  late     integer NOT NULL,
  stopped  integer NOT NULL,
  unknown  integer NOT NULL,
  gone     integer NOT NULL,
  CONSTRAINT org_pk PRIMARY KEY (org_id)
);

CREATE TABLE pub_nablyudatel.dataset (
  uri           text NOT NULL,
  org_id        integer NOT NULL,
  name          text NOT NULL,
  terms_id      integer,
  version       text,
  reported      boolean NOT NULL,
  created_at    timestamptz,
  updated_at    timestamptz,
  n_resources   integer NOT NULL,
  first_seen_at timestamptz NOT NULL,
  gone_at       timestamptz,
  used_by       text,
  updates       integer NOT NULL,
  median_days   numeric(8, 1),
  last_update   date,
  status        text NOT NULL,
  CONSTRAINT dataset_pk PRIMARY KEY (uri),
  CONSTRAINT dataset_org_fk FOREIGN KEY (org_id) REFERENCES pub_nablyudatel.org (org_id) DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX dataset_org_idx ON pub_nablyudatel.dataset (org_id);

CREATE TABLE pub_nablyudatel.resource (
  uri         text NOT NULL,
  dataset_uri text NOT NULL,
  name        text NOT NULL,
  version     text,
  created_at  timestamptz,
  updated_at  timestamptz,
  gone_at     timestamptz,
  copies      integer,
  copy_at     timestamptz,
  CONSTRAINT resource_pk PRIMARY KEY (uri),
  CONSTRAINT resource_dataset_fk FOREIGN KEY (dataset_uri) REFERENCES pub_nablyudatel.dataset (uri) DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX resource_dataset_idx ON pub_nablyudatel.resource (dataset_uri);

CREATE TABLE pub_nablyudatel.event (
  event_id     bigint NOT NULL,
  at           timestamptz NOT NULL,
  kind         text NOT NULL,
  dataset_uri  text NOT NULL,
  resource_uri text,
  was          text,
  now          text,
  CONSTRAINT event_pk PRIMARY KEY (event_id),
  CONSTRAINT event_dataset_fk FOREIGN KEY (dataset_uri) REFERENCES pub_nablyudatel.dataset (uri) DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX event_at_idx ON pub_nablyudatel.event (at);
CREATE INDEX event_dataset_idx ON pub_nablyudatel.event (dataset_uri);

CREATE TABLE pub_nablyudatel.tool_source (
  slug       text NOT NULL,
  source     text NOT NULL,
  label      text NOT NULL,
  status     text NOT NULL,
  last_ok    timestamptz,
  row_count  bigint,
  url        text,
  error      text,
  CONSTRAINT tool_source_pk PRIMARY KEY (slug, source)
);

COMMENT ON TABLE pub_nablyudatel.sweep IS 'Последният приет обход на каталога на data.egov.bg.';
COMMENT ON TABLE pub_nablyudatel.org IS 'Организациите в data.egov.bg и състоянието на наборите им.';
COMMENT ON TABLE pub_nablyudatel.dataset IS 'Наборите с ритъм и състояние към датата на обхода.';
COMMENT ON TABLE pub_nablyudatel.resource IS 'Ресурсите на наборите и копията в архива.';
COMMENT ON TABLE pub_nablyudatel.event IS 'Изчезнали, върнати, нови набори и пренаписани ресурси.';
COMMENT ON TABLE pub_nablyudatel.tool_source IS 'Свежестта на източниците на инструментите на Прозрачност.';

DO $$ BEGIN
  IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'nablyudatel_web') THEN
    GRANT USAGE ON SCHEMA pub_nablyudatel TO nablyudatel_web;
    GRANT SELECT ON ALL TABLES IN SCHEMA pub_nablyudatel TO nablyudatel_web;
    ALTER DEFAULT PRIVILEGES IN SCHEMA pub_nablyudatel GRANT SELECT ON TABLES TO nablyudatel_web;
  END IF;
END $$;
