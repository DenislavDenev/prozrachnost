-- Администрация и ЗДОИ in the shared database: the landing zone administracia_src and the clean tables administracia.
-- The ledger (runs, files, loads, holds, changes, checks) is the shared schema ops; the places are core.*.
-- A correction never overwrites: the old row gets superseded_at and a new one is added. Nothing is deleted.
-- No column anywhere holds the text of a request or of an answer: it never leaves the page it was read from.
DO $$ BEGIN
  IF to_regnamespace('administracia_src') IS NULL THEN CREATE SCHEMA administracia_src; END IF;
  IF to_regnamespace('administracia') IS NULL THEN CREATE SCHEMA administracia; END IF;
END $$;
COMMENT ON SCHEMA administracia_src IS 'Администрация и ЗДОИ, приемна зона: прочетеното от източниците, ред по ред.';
COMMENT ON SCHEMA administracia IS 'Администрация и ЗДОИ: заявления по ЗДОИ (само метаданни), структури с щат и жалби до Омбудсмана.';

-- ---------------------------------------------------------------- landing

CREATE TABLE administracia_src.pitay_application (
  load_id     bigint NOT NULL,
  app_id      integer NOT NULL,
  reg_no      text NOT NULL,
  institution text NOT NULL,
  eik         text,
  kind        text NOT NULL,
  status      text NOT NULL,
  submitted   date NOT NULL,
  deadline    date,
  decided     date,
  reason      text,
  extended    boolean NOT NULL,
  documents   integer NOT NULL,
  CONSTRAINT pitay_application_pk PRIMARY KEY (load_id, app_id),
  CONSTRAINT pitay_application_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE administracia_src.pitay_application IS 'Страницата на едно заявление: само метаданните, без никакъв текст.';

CREATE TABLE administracia_src.pitay_list_row (
  load_id     bigint NOT NULL,
  app_id      integer NOT NULL,
  institution text NOT NULL,
  eik         text,
  kind        text NOT NULL,
  status      text NOT NULL,
  submitted   date NOT NULL,
  CONSTRAINT pitay_list_row_pk PRIMARY KEY (load_id, app_id),
  CONSTRAINT pitay_list_row_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE administracia_src.pitay_list_row IS 'Един ред от списъка на всички заявления.';

CREATE TABLE administracia_src.pitay_stat (
  load_id     bigint NOT NULL,
  institution text NOT NULL,
  kind        text NOT NULL,
  status      text NOT NULL,
  n           integer NOT NULL,
  CONSTRAINT pitay_stat_pk PRIMARY KEY (load_id, institution, kind, status),
  CONSTRAINT pitay_stat_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE administracia_src.pitay_stat IS 'Статистиката на платформата по задължен субект, вид заявител и статус.';

CREATE TABLE administracia_src.pitay_counter (
  load_id  bigint NOT NULL,
  filed    integer NOT NULL,
  users    integer NOT NULL,
  subjects integer NOT NULL,
  overdue  integer NOT NULL,
  CONSTRAINT pitay_counter_pk PRIMARY KEY (load_id),
  CONSTRAINT pitay_counter_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE administracia_src.pitay_counter IS 'Броячите на началната страница на платформата.';

CREATE TABLE administracia_src.iisda_structure (
  load_id        bigint NOT NULL,
  category       text NOT NULL,
  row_key        text NOT NULL,
  name           text NOT NULL,
  iisda_id       integer,
  eik            text,
  district       text,
  municipality   text,
  staff_total    numeric(10,2),
  staff_civil    numeric(10,2),
  staff_labour   numeric(10,2),
  vacant_total   numeric(10,2),
  vacant_civil   numeric(10,2),
  vacant_labour  numeric(10,2),
  CONSTRAINT iisda_structure_pk PRIMARY KEY (load_id, row_key),
  CONSTRAINT iisda_structure_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE administracia_src.iisda_structure IS 'Структурите на една категория от административния регистър.';

CREATE TABLE administracia_src.ombudsman_row (
  load_id       bigint NOT NULL,
  row_key       text NOT NULL,
  number        integer NOT NULL,
  filed         date NOT NULL,
  applicant     text NOT NULL,
  body_category text,
  body          text,
  right_area    text,
  complaint     text,
  state         text,
  CONSTRAINT ombudsman_row_pk PRIMARY KEY (load_id, row_key),
  CONSTRAINT ombudsman_row_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE administracia_src.ombudsman_row IS 'Редовете на регистъра на жалбите за един месец.';

CREATE TABLE administracia_src.crawl (
  app_id        integer NOT NULL,
  tried_at      timestamptz NOT NULL,
  outcome       text NOT NULL,
  missing_since timestamptz,
  CONSTRAINT crawl_pk PRIMARY KEY (app_id),
  CONSTRAINT crawl_outcome_ck CHECK (outcome IN ('ok', 'missing', 'invalid'))
);
COMMENT ON TABLE administracia_src.crawl IS 'Докъде е стигнало обхождането: кога е опитано всяко заявление и какво е станало.';

CREATE TABLE administracia_src.ombudsman_month (
  month   date NOT NULL,
  read_at timestamptz NOT NULL,
  rows    integer NOT NULL,
  CONSTRAINT ombudsman_month_pk PRIMARY KEY (month)
);
COMMENT ON TABLE administracia_src.ombudsman_month IS 'Месеците от регистъра на Омбудсмана, които са прочетени, и колко реда има всеки.';

-- ---------------------------------------------------------------- clean

CREATE TABLE administracia.application (
  id            bigint GENERATED ALWAYS AS IDENTITY,
  app_id        integer NOT NULL,
  reg_no        text NOT NULL,
  institution   text NOT NULL,
  eik           text,
  kind          text NOT NULL,
  status        text NOT NULL,
  submitted     date NOT NULL,
  deadline      date,
  decided       date,
  reason        text,
  extended      boolean NOT NULL,
  documents     integer NOT NULL,
  load_id       bigint NOT NULL,
  first_seen_at timestamptz NOT NULL,
  superseded_at timestamptz,
  gone_at       timestamptz,
  CONSTRAINT application_pk PRIMARY KEY (id),
  CONSTRAINT application_kind_ck CHECK (kind IN ('person', 'legal'))
);
CREATE UNIQUE INDEX application_current_idx ON administracia.application (app_id) WHERE superseded_at IS NULL;
COMMENT ON TABLE administracia.application IS 'Заявление по ЗДОИ от страницата му: метаданни с история.';
COMMENT ON COLUMN administracia.application.deadline IS 'Срокът, както го дава платформата (може да е удължен); не се изчислява.';
COMMENT ON COLUMN administracia.application.decided IS 'Денят на първото крайно решение.';

CREATE TABLE administracia.listed (
  id            bigint GENERATED ALWAYS AS IDENTITY,
  app_id        integer NOT NULL,
  institution   text NOT NULL,
  eik           text,
  kind          text NOT NULL,
  status        text NOT NULL,
  submitted     date NOT NULL,
  load_id       bigint NOT NULL,
  first_seen_at timestamptz NOT NULL,
  superseded_at timestamptz,
  gone_at       timestamptz,
  CONSTRAINT listed_pk PRIMARY KEY (id)
);
CREATE UNIQUE INDEX listed_current_idx ON administracia.listed (app_id) WHERE superseded_at IS NULL;
COMMENT ON TABLE administracia.listed IS 'Заявление, както е в списъка на платформата, с история.';

CREATE TABLE administracia.stat (
  id            bigint GENERATED ALWAYS AS IDENTITY,
  institution   text NOT NULL,
  kind          text NOT NULL,
  status        text NOT NULL,
  n             integer NOT NULL,
  load_id       bigint NOT NULL,
  first_seen_at timestamptz NOT NULL,
  superseded_at timestamptz,
  CONSTRAINT stat_pk PRIMARY KEY (id)
);
CREATE UNIQUE INDEX stat_current_idx ON administracia.stat (institution, kind, status) WHERE superseded_at IS NULL;
COMMENT ON TABLE administracia.stat IS 'Официалната статистика на платформата по институция, вид заявител и статус.';

CREATE TABLE administracia.counter (
  read_on  date NOT NULL,
  filed    integer NOT NULL,
  users    integer NOT NULL,
  subjects integer NOT NULL,
  overdue  integer NOT NULL,
  load_id  bigint NOT NULL,
  CONSTRAINT counter_pk PRIMARY KEY (read_on)
);
COMMENT ON TABLE administracia.counter IS 'Броячите на платформата по дни.';

CREATE TABLE administracia.structure (
  id            bigint GENERATED ALWAYS AS IDENTITY,
  category      text NOT NULL,
  row_key       text NOT NULL,
  name          text NOT NULL,
  iisda_id      integer,
  eik           text,
  district      text,
  municipality  text,
  staff_total   numeric(10,2),
  staff_civil   numeric(10,2),
  staff_labour  numeric(10,2),
  vacant_total  numeric(10,2),
  vacant_civil  numeric(10,2),
  vacant_labour numeric(10,2),
  load_id       bigint NOT NULL,
  first_seen_at timestamptz NOT NULL,
  superseded_at timestamptz,
  gone_at       timestamptz,
  CONSTRAINT structure_pk PRIMARY KEY (id)
);
CREATE UNIQUE INDEX structure_current_idx ON administracia.structure (category, row_key) WHERE superseded_at IS NULL;
COMMENT ON TABLE administracia.structure IS 'Административна структура с щатна численост и незаети бройки, с история.';
COMMENT ON COLUMN administracia.structure.row_key IS 'Номерът в регистъра; за структура без органиграма е името. Две общини се казват Бяла.';

CREATE TABLE administracia.complaint (
  id            bigint GENERATED ALWAYS AS IDENTITY,
  month         date NOT NULL,
  row_key       text NOT NULL,
  number        integer NOT NULL,
  filed         date NOT NULL,
  applicant     text NOT NULL,
  body_category text,
  body          text,
  right_area    text,
  complaint     text,
  state         text,
  load_id       bigint NOT NULL,
  first_seen_at timestamptz NOT NULL,
  superseded_at timestamptz,
  CONSTRAINT complaint_pk PRIMARY KEY (id)
);
CREATE UNIQUE INDEX complaint_current_idx ON administracia.complaint (month, row_key) WHERE superseded_at IS NULL;
COMMENT ON TABLE administracia.complaint IS 'Жалба или сигнал до Омбудсмана според публичния регистър, без имена.';

-- one row per application: the page where it has been read, else the list; a status the list saw change later wins
CREATE VIEW administracia.request AS
WITH a AS (SELECT * FROM administracia.application WHERE superseded_at IS NULL),
     l AS (SELECT * FROM administracia.listed WHERE superseded_at IS NULL),
     asof AS (SELECT max(loaded_at)::date AS day FROM ops.load
              WHERE tool = 'administracia' AND source IN ('foi-detail', 'foi-list') AND status <> 'rejected'),
     r AS (
  SELECT app_id, a.reg_no, COALESCE(a.institution, l.institution) AS institution, COALESCE(a.eik, l.eik) AS eik,
         COALESCE(a.kind, l.kind) AS kind,
         CASE WHEN a.app_id IS NULL OR l.first_seen_at > a.first_seen_at THEN COALESCE(l.status, a.status)
              ELSE a.status END AS status,
         COALESCE(a.submitted, l.submitted) AS submitted, a.deadline, a.decided, a.reason,
         COALESCE(a.extended, false) AS extended, a.documents, a.app_id IS NOT NULL AS detailed,
         COALESCE(a.gone_at, l.gone_at) AS gone_at
  FROM a FULL JOIN l USING (app_id))
SELECT r.*, CASE
         WHEN r.decided IS NOT NULL AND r.deadline IS NOT NULL THEN
              CASE WHEN r.decided <= r.deadline THEN 'on_time' ELSE 'late' END
         WHEN r.status = 'no_decision' THEN 'overdue'
         WHEN r.decided IS NULL AND r.status IN ('received', 'awaiting', 'processing', 'reopened') THEN
              CASE WHEN r.deadline < asof.day THEN 'overdue' ELSE 'open' END
       END AS outcome
FROM r CROSS JOIN asof;
COMMENT ON VIEW administracia.request IS 'Едно заявление с най-новото, което се знае за него, и спазен ли е срокът.';

CREATE VIEW administracia.source_state AS
SELECT DISTINCT ON (l.source) l.source, l.loaded_at AS last_read,
       (SELECT max(o.loaded_at) FROM ops.load o WHERE o.tool = l.tool AND o.source = l.source
          AND o.status IN ('loaded', 'confirmed', 'unchanged')) AS last_ok,
       CASE WHEN l.status IN ('loaded', 'confirmed', 'unchanged') THEN 'ok' WHEN l.status = 'held' THEN 'held' ELSE 'invalid' END AS status,
       l.reason AS error, l.rows
FROM ops.load l
WHERE l.tool = 'administracia'
ORDER BY l.source, l.loaded_at DESC, l.load_id DESC;
COMMENT ON VIEW administracia.source_state IS 'Последното четене на всеки източник: кога и с какъв резултат.';

CREATE VIEW administracia.source_problem AS
SELECT source, ref, CASE status WHEN 'held' THEN 'held' ELSE 'invalid' END AS status, reason AS error, loaded_at AS last_read
FROM (SELECT DISTINCT ON (source, ref) source, ref, status, reason, loaded_at FROM ops.load WHERE tool = 'administracia'
      ORDER BY source, ref, loaded_at DESC, load_id DESC) last
WHERE status IN ('held', 'rejected');
COMMENT ON VIEW administracia.source_problem IS 'Ресурсите, чийто последен прочит е задържан или отхвърлен.';
