-- Здравни пари in the shared database: the landing zone zdrave_src and the clean tables zdrave.
-- The ledger (runs, files, loads, holds, changes, checks) is the shared schema ops; the places are core.*.
-- A correction never overwrites: the old row gets superseded_at and a new one is added. Nothing is deleted.
DO $$ BEGIN
  IF to_regnamespace('zdrave_src') IS NULL THEN CREATE SCHEMA zdrave_src; END IF;
  IF to_regnamespace('zdrave') IS NULL THEN CREATE SCHEMA zdrave; END IF;
END $$;
COMMENT ON SCHEMA zdrave_src IS 'Здравни пари, приемна зона: прочетеното от файловете на НЗОК, ред по ред.';
COMMENT ON SCHEMA zdrave IS 'Здравни пари: плащанията на НЗОК по лечебни заведения, в СЕБРА и лекарственият списък.';

-- the numbers and names of the regional funds as the files write them
CREATE TABLE zdrave.rzok (
  rzok_code   text NOT NULL,
  name        text NOT NULL,
  oblast_code text NOT NULL,
  CONSTRAINT rzok_pk PRIMARY KEY (rzok_code),
  CONSTRAINT rzok_name_uq UNIQUE (name),
  CONSTRAINT rzok_oblast_fk FOREIGN KEY (oblast_code) REFERENCES core.oblast (oblast_code)
);
COMMENT ON TABLE zdrave.rzok IS 'Районните здравноосигурителни каси и областта на всяка.';
INSERT INTO zdrave.rzok (rzok_code, name, oblast_code) VALUES
  ('01', 'Благоевград', 'BLG'),
  ('02', 'Бургас', 'BGS'),
  ('03', 'Варна', 'VAR'),
  ('04', 'Велико Търново', 'VTR'),
  ('05', 'Видин', 'VID'),
  ('06', 'Враца', 'VRC'),
  ('07', 'Габрово', 'GAB'),
  ('08', 'Добрич', 'DOB'),
  ('09', 'Кърджали', 'KRZ'),
  ('10', 'Кюстендил', 'KNL'),
  ('11', 'Ловеч', 'LOV'),
  ('12', 'Монтана', 'MON'),
  ('13', 'Пазарджик', 'PAZ'),
  ('14', 'Перник', 'PER'),
  ('15', 'Плевен', 'PVN'),
  ('16', 'Пловдив', 'PDV'),
  ('17', 'Разград', 'RAZ'),
  ('18', 'Русе', 'RSE'),
  ('19', 'Силистра', 'SLS'),
  ('20', 'Сливен', 'SLV'),
  ('21', 'Смолян', 'SML'),
  ('22', 'София град', 'SOF'),
  ('23', 'София област', 'SFO'),
  ('24', 'Стара Загора', 'SZR'),
  ('25', 'Търговище', 'TGV'),
  ('26', 'Хасково', 'HKV'),
  ('27', 'Шумен', 'SHU'),
  ('28', 'Ямбол', 'JAM');

-- ---------------------------------------------------------------- landing

CREATE TABLE zdrave_src.bmp_file (
  load_id      bigint NOT NULL,
  category     text NOT NULL,
  as_of        date NOT NULL,
  form         text NOT NULL,
  currency     text NOT NULL,
  url          text NOT NULL,
  stated_total numeric NOT NULL,
  stated_month numeric,
  stated_count numeric,
  notes        text[] NOT NULL,
  CONSTRAINT bmp_file_pk PRIMARY KEY (load_id),
  CONSTRAINT bmp_file_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE zdrave_src.bmp_file IS 'Един PDF с плащания по лечебни заведения: общият му ред и бележките за него.';

CREATE TABLE zdrave_src.bmp_row (
  load_id   bigint NOT NULL,
  reg_no    text NOT NULL,
  rzok_name text NOT NULL,
  name      text NOT NULL,
  total     numeric NOT NULL,
  CONSTRAINT bmp_row_pk PRIMARY KEY (load_id, reg_no),
  CONSTRAINT bmp_row_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE zdrave_src.bmp_row IS 'Редът на едно лечебно заведение: от 1 януари до датата на файла, в оригиналната валута.';

CREATE TABLE zdrave_src.bmp_month (
  load_id bigint NOT NULL,
  reg_no  text NOT NULL,
  month   integer NOT NULL,
  amount  numeric,
  CONSTRAINT bmp_month_pk PRIMARY KEY (load_id, reg_no, month),
  CONSTRAINT bmp_month_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE zdrave_src.bmp_month IS 'Сумите по месеци, както са колоните на файла. Празна клетка е NULL, не нула.';

CREATE TABLE zdrave_src.sebra_row (
  load_id     bigint NOT NULL,
  day         date NOT NULL,
  code        text NOT NULL,
  seq         integer NOT NULL,
  description text NOT NULL,
  count       integer NOT NULL,
  amount      numeric NOT NULL,
  currency    text NOT NULL,
  CONSTRAINT sebra_row_pk PRIMARY KEY (load_id, day, code, seq),
  CONSTRAINT sebra_row_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE zdrave_src.sebra_row IS 'Редовете на блока на НЗОК в СЕБРА за всеки ден.';

CREATE TABLE zdrave_src.pls_row (
  load_id  bigint NOT NULL,
  key      text NOT NULL,
  atc      text NOT NULL,
  inn      text NOT NULL,
  product  text NOT NULL,
  form     text NOT NULL,
  strength text NOT NULL,
  unit     text NOT NULL,
  pack     text NOT NULL,
  holder   text NOT NULL,
  CONSTRAINT pls_row_pk PRIMARY KEY (load_id, key),
  CONSTRAINT pls_row_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE zdrave_src.pls_row IS 'Продуктите в Приложение № 1 на Позитивния лекарствен списък.';

-- ---------------------------------------------------------------- clean

CREATE TABLE zdrave.report (
  category      text NOT NULL CHECK (category IN ('care', 'devices', 'drugs')),
  as_of         date NOT NULL,
  year          integer NOT NULL,
  form          text NOT NULL CHECK (form IN ('ytd', 'months')),
  currency      text NOT NULL CHECK (currency IN ('BGN', 'EUR')),
  url           text NOT NULL,
  stated_total  numeric(20,2) NOT NULL,
  stated_month  numeric(20,2),
  stated_count  integer,
  hospitals     integer NOT NULL,
  notes         text[] NOT NULL,
  load_id       bigint NOT NULL,
  first_seen_at timestamptz NOT NULL,
  superseded_at timestamptz
);
CREATE UNIQUE INDEX report_current_uq ON zdrave.report (category, as_of) WHERE superseded_at IS NULL;
COMMENT ON TABLE zdrave.report IS 'Един отчет на НЗОК: вид плащане, дата „към“, валута и общите му числа.';

CREATE TABLE zdrave.report_row (
  category      text NOT NULL,
  as_of         date NOT NULL,
  reg_no        text NOT NULL,
  rzok_code     text NOT NULL,
  name          text NOT NULL,
  total         numeric(20,2) NOT NULL,
  load_id       bigint NOT NULL,
  first_seen_at timestamptz NOT NULL,
  superseded_at timestamptz,
  CONSTRAINT report_row_rzok_fk FOREIGN KEY (rzok_code) REFERENCES zdrave.rzok (rzok_code)
);
CREATE UNIQUE INDEX report_row_current_uq ON zdrave.report_row (category, as_of, reg_no) WHERE superseded_at IS NULL;
COMMENT ON TABLE zdrave.report_row IS 'Изплатеното на лечебно заведение от 1 януари до датата на отчета. Ключът е рег. № на заведението (без номер в оригинала: noreg:РЗОК:име).';

CREATE TABLE zdrave.report_month (
  category      text NOT NULL,
  as_of         date NOT NULL,
  reg_no        text NOT NULL,
  month         date NOT NULL,
  amount        numeric(20,2),
  load_id       bigint NOT NULL,
  first_seen_at timestamptz NOT NULL,
  superseded_at timestamptz
);
CREATE UNIQUE INDEX report_month_current_uq ON zdrave.report_month (category, as_of, reg_no, month) WHERE superseded_at IS NULL;
CREATE INDEX report_month_month_idx ON zdrave.report_month (category, month, as_of) WHERE superseded_at IS NULL;
COMMENT ON TABLE zdrave.report_month IS 'Сумата за един месец според един отчет.';

CREATE TABLE zdrave.sebra (
  month         date NOT NULL,
  day           date NOT NULL,
  code          text NOT NULL,
  seq           integer NOT NULL,
  description   text NOT NULL,
  count         integer NOT NULL,
  amount        numeric(20,2) NOT NULL,
  currency      text NOT NULL CHECK (currency IN ('BGN', 'EUR')),
  load_id       bigint NOT NULL,
  first_seen_at timestamptz NOT NULL,
  superseded_at timestamptz
);
CREATE UNIQUE INDEX sebra_current_uq ON zdrave.sebra (day, code, seq) WHERE superseded_at IS NULL;
COMMENT ON TABLE zdrave.sebra IS 'Плащанията на НЗОК в СЕБРА по ден и код.';

CREATE TABLE zdrave.pls_file (
  effective     date NOT NULL,
  url           text NOT NULL,
  products      integer NOT NULL,
  load_id       bigint NOT NULL,
  first_seen_at timestamptz NOT NULL,
  superseded_at timestamptz
);
CREATE UNIQUE INDEX pls_file_current_uq ON zdrave.pls_file (effective) WHERE superseded_at IS NULL;
COMMENT ON TABLE zdrave.pls_file IS 'Всеки прочетен лекарствен списък и датата, от която е в сила.';

CREATE TABLE zdrave.pls_product (
  effective     date NOT NULL,
  key           text NOT NULL,
  atc           text NOT NULL,
  inn           text NOT NULL,
  product       text NOT NULL,
  form          text NOT NULL,
  strength      text NOT NULL,
  unit          text NOT NULL,
  pack          text NOT NULL,
  holder        text NOT NULL,
  load_id       bigint NOT NULL,
  first_seen_at timestamptz NOT NULL,
  superseded_at timestamptz
);
CREATE UNIQUE INDEX pls_product_current_uq ON zdrave.pls_product (effective, key) WHERE superseded_at IS NULL;
COMMENT ON TABLE zdrave.pls_product IS 'Продуктите на един лекарствен списък.';
COMMENT ON COLUMN zdrave.pls_product.holder IS 'Притежателят на разрешението за употреба: дружество.';

CREATE VIEW zdrave.source_state AS
SELECT DISTINCT ON (l.source) l.source, l.loaded_at AS last_read,
       (SELECT max(o.loaded_at) FROM ops.load o WHERE o.tool = l.tool AND o.source = l.source
          AND o.status IN ('loaded', 'confirmed', 'unchanged')) AS last_ok,
       CASE WHEN l.status IN ('loaded', 'confirmed', 'unchanged') THEN 'ok' WHEN l.status = 'held' THEN 'held' ELSE 'invalid' END AS status,
       l.reason AS error, l.rows
FROM ops.load l
WHERE l.tool = 'zdrave'
ORDER BY l.source, l.loaded_at DESC, l.load_id DESC;
COMMENT ON VIEW zdrave.source_state IS 'Последното четене на всеки източник: кога и с какъв резултат.';

CREATE VIEW zdrave.source_problem AS
SELECT source, ref, CASE status WHEN 'held' THEN 'held' ELSE 'invalid' END AS status, reason AS error, loaded_at AS last_read
FROM (SELECT DISTINCT ON (source, ref) source, ref, status, reason, loaded_at FROM ops.load WHERE tool = 'zdrave'
      ORDER BY source, ref, loaded_at DESC, load_id DESC) last
WHERE status IN ('held', 'rejected');
COMMENT ON VIEW zdrave.source_problem IS 'Ресурсите, чийто последен прочит е задържан или отхвърлен.';
