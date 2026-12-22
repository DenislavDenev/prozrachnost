-- Труд и пенсии in the shared database: the landing zone trud_src and the clean tables trud. The ledger is the shared
-- schema ops; the places are core.*. A correction never overwrites: the old row gets superseded_at.
DO $$ BEGIN
  IF to_regnamespace('trud_src') IS NULL THEN CREATE SCHEMA trud_src; END IF;
  IF to_regnamespace('trud') IS NULL THEN CREATE SCHEMA trud; END IF;
END $$;
COMMENT ON SCHEMA trud_src IS 'Труд и пенсии, приемна зона: прочетеното от източниците, ред по ред.';
COMMENT ON SCHEMA trud IS 'Труд и пенсии: регистрирана безработица, пенсии и обезщетения, заплати.';

-- ---------------------------------------------------------------- landing

CREATE TABLE trud_src.az_row (
  load_id    bigint NOT NULL,
  month      date NOT NULL,
  row_key    text NOT NULL,
  registered integer NOT NULL,
  delta      integer NOT NULL,
  hired      integer NOT NULL,
  youth      integer NOT NULL,
  long_term  integer NOT NULL,
  vacancies  integer NOT NULL,
  rate       numeric(6,2) NOT NULL,
  rate_delta numeric(6,2) NOT NULL,
  mismatch   text NOT NULL,
  CONSTRAINT az_row_pk PRIMARY KEY (load_id, row_key),
  CONSTRAINT az_row_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE trud_src.az_row IS 'Редовете на Приложение №1 на Агенция по заетостта: страната и 28-те области.';

CREATE TABLE trud_src.noi_row (
  load_id          bigint NOT NULL,
  dataset          text NOT NULL,
  tp_no            integer NOT NULL,
  year             integer NOT NULL,
  tp_name          text NOT NULL,
  oblast           text,
  value            bigint,
  excludes_foreign boolean NOT NULL,
  CONSTRAINT noi_row_pk PRIMARY KEY (load_id, tp_no, year),
  CONSTRAINT noi_row_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE trud_src.noi_row IS 'Клетките на един набор на НОИ от data.egov.bg.';

CREATE TABLE trud_src.wage_row (
  load_id bigint NOT NULL,
  level   text NOT NULL,
  name    text NOT NULL,
  year    integer NOT NULL,
  nuts    text NOT NULL,
  oblast  text,
  wage    integer,
  CONSTRAINT wage_row_pk PRIMARY KEY (load_id, level, name, year),
  CONSTRAINT wage_row_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE trud_src.wage_row IS 'Клетките на таблицата на НСИ за средната годишна заплата.';

-- ---------------------------------------------------------------- clean

CREATE TABLE trud.unemployment (
  unemployment_id bigint GENERATED ALWAYS AS IDENTITY,
  month           date NOT NULL,
  place           text NOT NULL,
  oblast_code     text,
  registered      integer NOT NULL,
  delta           integer NOT NULL,
  hired           integer NOT NULL,
  youth           integer NOT NULL,
  long_term       integer NOT NULL,
  vacancies       integer NOT NULL,
  rate            numeric(6,2) NOT NULL,
  rate_delta      numeric(6,2) NOT NULL,
  mismatch        text NOT NULL,
  file_url        text NOT NULL,
  load_id         bigint NOT NULL,
  first_seen_at   timestamptz NOT NULL,
  superseded_at   timestamptz,
  CONSTRAINT unemployment_pk PRIMARY KEY (unemployment_id),
  CONSTRAINT unemployment_oblast_fk FOREIGN KEY (oblast_code) REFERENCES core.oblast (oblast_code),
  CONSTRAINT unemployment_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id),
  CONSTRAINT unemployment_month_ck CHECK (extract(day FROM month) = 1),
  CONSTRAINT unemployment_place_ck CHECK ((place = 'BG') = (oblast_code IS NULL))
);
CREATE UNIQUE INDEX unemployment_current_uq ON trud.unemployment (month, place) WHERE superseded_at IS NULL;
COMMENT ON TABLE trud.unemployment IS 'Регистрирана безработица по месеци, за страната и по области (Агенция по заетостта).';
COMMENT ON COLUMN trud.unemployment.month IS 'Първият ден на месеца, за който е бюлетинът.';
COMMENT ON COLUMN trud.unemployment.place IS 'BG за страната, иначе кодът на областта.';
COMMENT ON COLUMN trud.unemployment.registered IS 'Регистрирани безработни в края на месеца, брой.';
COMMENT ON COLUMN trud.unemployment.delta IS 'Прирастът спрямо предишния месец, както го дава АЗ.';
COMMENT ON COLUMN trud.unemployment.hired IS 'Постъпили на работа през месеца, брой.';
COMMENT ON COLUMN trud.unemployment.youth IS 'Безработни до 29 години включително, брой.';
COMMENT ON COLUMN trud.unemployment.long_term IS 'Безработни с регистрация над 1 година, брой.';
COMMENT ON COLUMN trud.unemployment.vacancies IS 'Заявени през месеца свободни работни места, брой.';
COMMENT ON COLUMN trud.unemployment.rate IS 'Равнище на регистрираната безработица, %.';
COMMENT ON COLUMN trud.unemployment.rate_delta IS 'Изменение на равнището спрямо предишния месец, процентни пункта.';
COMMENT ON COLUMN trud.unemployment.mismatch IS 'За реда на страната: колоните, в които самият оригинал не равнява със сбора по области; иначе празно.';
COMMENT ON COLUMN trud.unemployment.file_url IS 'Файлът на АЗ, от който е редът.';

CREATE TABLE trud.noi (
  noi_id           bigint GENERATED ALWAYS AS IDENTITY,
  dataset          text NOT NULL,
  tp_no            integer NOT NULL,
  year             integer NOT NULL,
  tp_name          text NOT NULL,
  oblast_code      text,
  value            bigint,
  excludes_foreign boolean NOT NULL,
  load_id          bigint NOT NULL,
  first_seen_at    timestamptz NOT NULL,
  superseded_at    timestamptz,
  CONSTRAINT noi_pk PRIMARY KEY (noi_id),
  CONSTRAINT noi_oblast_fk FOREIGN KEY (oblast_code) REFERENCES core.oblast (oblast_code),
  CONSTRAINT noi_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
CREATE UNIQUE INDEX noi_current_uq ON trud.noi (dataset, tp_no, year) WHERE superseded_at IS NULL;
COMMENT ON TABLE trud.noi IS 'Пенсии, пенсионери и обезщетения по териториални поделения на НОИ и години.';
COMMENT ON COLUMN trud.noi.dataset IS 'pensions, pensioners, unemployment, maternity, sick_general или sick_work.';
COMMENT ON COLUMN trud.noi.tp_no IS '0 за „Общо“, 1-28 поделенията, 29 международни спогодби, 30 граждани на други държави.';
COMMENT ON COLUMN trud.noi.value IS 'Брой, както е в набора; NULL когато клетката е празна.';
COMMENT ON COLUMN trud.noi.excludes_foreign IS '„Общо“ за годината не включва реда „Граждани на други държави“ (така е в оригинала).';

CREATE TABLE trud.wage (
  wage_id       bigint GENERATED ALWAYS AS IDENTITY,
  level         text NOT NULL,
  name          text NOT NULL,
  year          integer NOT NULL,
  nuts2_code    text NOT NULL,
  oblast_code   text,
  wage_eur      integer,
  load_id       bigint NOT NULL,
  first_seen_at timestamptz NOT NULL,
  superseded_at timestamptz,
  CONSTRAINT wage_pk PRIMARY KEY (wage_id),
  CONSTRAINT wage_oblast_fk FOREIGN KEY (oblast_code) REFERENCES core.oblast (oblast_code),
  CONSTRAINT wage_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id),
  CONSTRAINT wage_level_ck CHECK (level IN ('region', 'oblast'))
);
CREATE UNIQUE INDEX wage_current_uq ON trud.wage (level, name, year) WHERE superseded_at IS NULL;
COMMENT ON TABLE trud.wage IS 'Средна годишна брутна заплата на наетите по статистически райони и области (НСИ), в евро.';
COMMENT ON COLUMN trud.wage.wage_eur IS 'Евро за година на един нает, както е в таблицата на НСИ.';
COMMENT ON COLUMN trud.wage.nuts2_code IS 'Статистическият район на реда или на областта.';

-- ---------------------------------------------------------------- sources

CREATE VIEW trud.source_state AS
SELECT DISTINCT ON (l.source) l.source, l.loaded_at AS last_read,
       (SELECT max(o.loaded_at) FROM ops.load o WHERE o.tool = l.tool AND o.source = l.source
          AND o.status IN ('loaded', 'confirmed', 'unchanged')) AS last_ok,
       CASE WHEN l.status IN ('loaded', 'confirmed', 'unchanged') THEN 'ok' WHEN l.status = 'held' THEN 'held' ELSE 'invalid' END AS status,
       l.reason AS error, l.rows
FROM ops.load l
WHERE l.tool = 'trud'
ORDER BY l.source, l.loaded_at DESC, l.load_id DESC;
COMMENT ON VIEW trud.source_state IS 'Последното четене на всеки източник: кога и с какъв резултат.';

CREATE VIEW trud.source_problem AS
SELECT source, ref, CASE status WHEN 'held' THEN 'held' ELSE 'invalid' END AS status, reason AS error, loaded_at AS last_read
FROM (SELECT DISTINCT ON (source, ref) source, ref, status, reason, loaded_at FROM ops.load WHERE tool = 'trud'
      ORDER BY source, ref, loaded_at DESC, load_id DESC) last
WHERE status IN ('held', 'rejected');
COMMENT ON VIEW trud.source_problem IS 'Ресурсите, чийто последен прочит е задържан или отхвърлен.';
