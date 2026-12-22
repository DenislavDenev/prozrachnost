-- Правосъдие in the shared database: the landing zone pravosadie_src and the clean tables pravosadie.
-- The ledger (runs, files, loads, holds, changes, checks) is the shared schema ops; the oblasts are core.oblast.
-- A correction never overwrites: the old row gets superseded_at and a new one is added. Nothing is deleted.
DO $$ BEGIN
  IF to_regnamespace('pravosadie_src') IS NULL THEN CREATE SCHEMA pravosadie_src; END IF;
  IF to_regnamespace('pravosadie') IS NULL THEN CREATE SCHEMA pravosadie; END IF;
END $$;
COMMENT ON SCHEMA pravosadie_src IS 'Правосъдие, приемна зона: редовете от таблиците на ВСС и справките на прокуратурата.';
COMMENT ON SCHEMA pravosadie IS 'Правосъдие: дела по съдилища и справките на прокуратурата, с историята на поправките.';

-- ---------------------------------------------------------------- landing

CREATE TABLE pravosadie_src.vss_file (
  load_id bigint NOT NULL, title text NOT NULL, kind text NOT NULL,
  CONSTRAINT vss_file_pk PRIMARY KEY (load_id),
  CONSTRAINT vss_file_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE pravosadie_src.vss_file IS 'Една таблица на ВСС: заглавието и вида, който е разпознат.';

CREATE TABLE pravosadie_src.summary_row (
  load_id bigint NOT NULL, grp text NOT NULL, indicator text NOT NULL, year integer NOT NULL, value numeric,
  sum_ok boolean NOT NULL, n integer NOT NULL,
  CONSTRAINT summary_row_pk PRIMARY KEY (load_id, grp, indicator, year),
  CONSTRAINT summary_row_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE pravosadie_src.summary_row IS 'Сравнителният отчет: вид съдилища, показател и година.';

CREATE TABLE pravosadie_src.load_row (
  load_id bigint NOT NULL, kind text NOT NULL, place text NOT NULL, name text NOT NULL, n integer NOT NULL,
  judges numeric, received numeric, for_review numeric, finished numeric, man_months numeric,
  load_received numeric, load_review numeric, load_finished numeric,
  actual_received numeric, actual_review numeric, actual_finished numeric,
  CONSTRAINT load_row_pk PRIMARY KEY (load_id, kind, place),
  CONSTRAINT load_row_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE pravosadie_src.load_row IS 'Таблицата за натовареността: един ред за всеки съд.';
COMMENT ON COLUMN pravosadie_src.load_row.name IS 'Името на съда, както е написано в таблицата.';

CREATE TABLE pravosadie_src.load_total (
  load_id bigint NOT NULL, judges numeric, received numeric, for_review numeric, finished numeric,
  CONSTRAINT load_total_pk PRIMARY KEY (load_id),
  CONSTRAINT load_total_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE pravosadie_src.load_total IS 'Общият ред на таблицата за натовареността, за сверката.';

CREATE TABLE pravosadie_src.movement_row (
  load_id bigint NOT NULL, category text NOT NULL, grp text NOT NULL, kind text NOT NULL, place text NOT NULL,
  n integer NOT NULL, pending_start numeric, received numeric, total numeric, finished numeric, within_3m numeric,
  pending_end numeric, consistent boolean NOT NULL,
  CONSTRAINT movement_row_pk PRIMARY KEY (load_id, category, kind, place),
  CONSTRAINT movement_row_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE pravosadie_src.movement_row IS 'Движението на делата по съдилища от една таблица.';

CREATE TABLE pravosadie_src.prb_row (
  load_id bigint NOT NULL, indicator text NOT NULL, year integer NOT NULL, value numeric, share numeric,
  footnote boolean NOT NULL, mismatch boolean NOT NULL, n integer NOT NULL,
  CONSTRAINT prb_row_pk PRIMARY KEY (load_id, indicator, year),
  CONSTRAINT prb_row_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE pravosadie_src.prb_row IS 'Редовете на една справка на прокуратурата.';

-- ---------------------------------------------------------------- clean

CREATE TABLE pravosadie.court (
  court_code text NOT NULL, kind text NOT NULL, place text NOT NULL, title text NOT NULL, oblast_code text NOT NULL,
  CONSTRAINT court_pk PRIMARY KEY (court_code),
  CONSTRAINT court_uq UNIQUE (kind, place),
  CONSTRAINT court_oblast_fk FOREIGN KEY (oblast_code) REFERENCES core.oblast (oblast_code)
);
COMMENT ON TABLE pravosadie.court IS 'Съдилищата от таблиците на ВСС, по ръчния списък db/ref/courts.csv.';
COMMENT ON COLUMN pravosadie.court.court_code IS 'Код в адресите: вид и град с латински букви.';
COMMENT ON COLUMN pravosadie.court.kind IS 'as, vas, vs, os, sgs, rs, adms, sns, asns.';
COMMENT ON COLUMN pravosadie.court.place IS 'Градът (или областта) от името на съда.';
COMMENT ON COLUMN pravosadie.court.title IS 'Името на съда.';
COMMENT ON COLUMN pravosadie.court.oblast_code IS 'Областта на седалището.';

CREATE TABLE pravosadie.file (
  year integer NOT NULL, table_no integer NOT NULL, url text NOT NULL, title text, kind text NOT NULL, error text,
  read_at timestamptz NOT NULL,
  CONSTRAINT file_pk PRIMARY KEY (year, table_no)
);
COMMENT ON TABLE pravosadie.file IS 'Всеки CSV файл от списъка на ВСС и какво стана с него.';
COMMENT ON COLUMN pravosadie.file.year IS 'Годината на публикацията.';
COMMENT ON COLUMN pravosadie.file.table_no IS 'Номерът на файла за годината.';
COMMENT ON COLUMN pravosadie.file.url IS 'Адресът при ВСС.';
COMMENT ON COLUMN pravosadie.file.title IS 'Заглавието на таблицата.';
COMMENT ON COLUMN pravosadie.file.kind IS 'summary, load, movement, other или error.';
COMMENT ON COLUMN pravosadie.file.error IS 'Защо файлът не е приет.';
COMMENT ON COLUMN pravosadie.file.read_at IS 'Кога е четен.';

CREATE TABLE pravosadie.summary (
  summary_id bigint GENERATED ALWAYS AS IDENTITY, year_file integer NOT NULL, grp text NOT NULL, indicator text NOT NULL,
  year integer NOT NULL, value numeric, sum_ok boolean NOT NULL, load_id bigint NOT NULL,
  first_seen_at timestamptz NOT NULL, superseded_at timestamptz,
  CONSTRAINT summary_pk PRIMARY KEY (summary_id),
  CONSTRAINT summary_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
CREATE UNIQUE INDEX summary_current_uq ON pravosadie.summary (year_file, grp, indicator, year) WHERE superseded_at IS NULL;

CREATE TABLE pravosadie.court_load (
  court_load_id bigint GENERATED ALWAYS AS IDENTITY, year integer NOT NULL, court_code text NOT NULL,
  judges numeric, received numeric, for_review numeric, finished numeric, man_months numeric,
  load_received numeric, load_review numeric, load_finished numeric,
  actual_received numeric, actual_review numeric, actual_finished numeric,
  load_id bigint NOT NULL, first_seen_at timestamptz NOT NULL, superseded_at timestamptz,
  CONSTRAINT court_load_pk PRIMARY KEY (court_load_id),
  CONSTRAINT court_load_court_fk FOREIGN KEY (court_code) REFERENCES pravosadie.court (court_code),
  CONSTRAINT court_load_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
CREATE UNIQUE INDEX court_load_current_uq ON pravosadie.court_load (year, court_code) WHERE superseded_at IS NULL;

CREATE TABLE pravosadie.load_total (
  total_id bigint GENERATED ALWAYS AS IDENTITY, year integer NOT NULL, judges numeric, received numeric,
  for_review numeric, finished numeric, load_id bigint NOT NULL, first_seen_at timestamptz NOT NULL,
  superseded_at timestamptz,
  CONSTRAINT load_total_pk PRIMARY KEY (total_id),
  CONSTRAINT load_total_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);

CREATE TABLE pravosadie.movement (
  movement_id bigint GENERATED ALWAYS AS IDENTITY, year integer NOT NULL, table_no integer NOT NULL,
  category text NOT NULL, court_code text NOT NULL,
  pending_start numeric, received numeric, total numeric, finished numeric, within_3m numeric, pending_end numeric,
  consistent boolean NOT NULL, load_id bigint NOT NULL, first_seen_at timestamptz NOT NULL, superseded_at timestamptz,
  CONSTRAINT movement_pk PRIMARY KEY (movement_id),
  CONSTRAINT movement_court_fk FOREIGN KEY (court_code) REFERENCES pravosadie.court (court_code),
  CONSTRAINT movement_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
CREATE UNIQUE INDEX movement_current_uq ON pravosadie.movement (year, category, court_code) WHERE superseded_at IS NULL;

CREATE TABLE pravosadie.prosecution (
  prosecution_id bigint GENERATED ALWAYS AS IDENTITY, report_year integer NOT NULL, report integer NOT NULL,
  indicator text NOT NULL, year integer NOT NULL, value numeric, share numeric, footnote boolean NOT NULL,
  mismatch boolean NOT NULL, n integer NOT NULL, load_id bigint NOT NULL, first_seen_at timestamptz NOT NULL,
  superseded_at timestamptz,
  CONSTRAINT prosecution_pk PRIMARY KEY (prosecution_id),
  CONSTRAINT prosecution_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
CREATE UNIQUE INDEX prosecution_current_uq ON pravosadie.prosecution (report_year, report, indicator, year)
  WHERE superseded_at IS NULL;

COMMENT ON TABLE pravosadie.summary IS 'Сравнителните отчети на ВСС, всяка публикация поотделно.';
COMMENT ON TABLE pravosadie.court_load IS 'Натовареността по съдилища и години.';
COMMENT ON TABLE pravosadie.load_total IS 'Общите редове на таблиците за натовареността.';
COMMENT ON TABLE pravosadie.movement IS 'Движението на делата по съдилища, вид дела и година.';
COMMENT ON TABLE pravosadie.prosecution IS 'Справките на прокуратурата, всяка публикация поотделно.';

DO $$ DECLARE r record; BEGIN
  FOR r IN SELECT c.table_name, c.column_name FROM information_schema.columns c
           WHERE c.table_schema = 'pravosadie' AND c.table_name IN ('summary','court_load','load_total','movement','prosecution')
  LOOP
    EXECUTE format('COMMENT ON COLUMN pravosadie.%I.%I IS %L', r.table_name, r.column_name, CASE r.column_name
      WHEN 'year' THEN 'Годината на данните.' WHEN 'year_file' THEN 'Годината на публикацията.'
      WHEN 'report_year' THEN 'Годината на справката.' WHEN 'report' THEN 'Номерът на справката, 1 до 6.'
      WHEN 'table_no' THEN 'Номерът на файла за годината.' WHEN 'grp' THEN 'Видът съдилища.'
      WHEN 'indicator' THEN 'Показателят.' WHEN 'value' THEN 'Стойността; празно е «няма данни».'
      WHEN 'share' THEN 'Дял до броя, когато източникът го дава.' WHEN 'footnote' THEN 'Числото е със звездичка при източника.'
      WHEN 'mismatch' THEN 'Общият ред не е сборът на частите в самия оригинал.'
      WHEN 'sum_ok' THEN 'Общият ред е сборът на групите в същата публикация.'
      WHEN 'category' THEN 'Вид дела: all, civil, criminal, admin_first, cassation.' WHEN 'court_code' THEN 'Съдът.'
      WHEN 'judges' THEN 'Брой съдии по щат за годината (по отчетите).' WHEN 'received' THEN 'Постъпили дела.'
      WHEN 'for_review' THEN 'Дела за разглеждане.' WHEN 'finished' THEN 'Свършени дела.' WHEN 'total' THEN 'Дела за разглеждане.'
      WHEN 'man_months' THEN 'Отработени човекомесеци.' WHEN 'within_3m' THEN 'Свършени в срок до 3 месеца.'
      WHEN 'pending_start' THEN 'Висящи в началото на годината.' WHEN 'pending_end' THEN 'Висящи в края на годината.'
      WHEN 'load_received' THEN 'Постъпили на съдия на месец, по щат.' WHEN 'load_review' THEN 'За разглеждане на съдия на месец, по щат.'
      WHEN 'load_finished' THEN 'Свършени на съдия на месец, по щат.'
      WHEN 'actual_received' THEN 'Постъпили на съдия на отработен месец.' WHEN 'actual_review' THEN 'За разглеждане на съдия на отработен месец.'
      WHEN 'actual_finished' THEN 'Свършени на съдия на отработен месец.' WHEN 'consistent' THEN 'Висящи и постъпили дават делата за разглеждане.'
      WHEN 'n' THEN 'Мястото на реда в справката.' WHEN 'load_id' THEN 'Зареждането.'
      WHEN 'first_seen_at' THEN 'Кога редът е видян за пръв път.' WHEN 'superseded_at' THEN 'Кога е заменен.'
      ELSE 'Пореден номер.' END);
  END LOOP;
END $$;

CREATE VIEW pravosadie.source_state AS
SELECT DISTINCT ON (l.source) l.source, l.loaded_at AS last_read,
       (SELECT max(o.loaded_at) FROM ops.load o WHERE o.tool = l.tool AND o.source = l.source
          AND o.status IN ('loaded', 'confirmed', 'unchanged')) AS last_ok,
       CASE WHEN l.status IN ('loaded', 'confirmed', 'unchanged') THEN 'ok' WHEN l.status = 'held' THEN 'held' ELSE 'invalid' END AS status,
       l.reason AS error
FROM ops.load l
WHERE l.tool = 'pravosadie'
ORDER BY l.source, l.loaded_at DESC, l.load_id DESC;
COMMENT ON VIEW pravosadie.source_state IS 'Последното четене на всеки източник: кога и с какъв резултат.';

CREATE VIEW pravosadie.source_problem AS
SELECT source, ref, CASE status WHEN 'held' THEN 'held' ELSE 'invalid' END AS status, reason AS error, loaded_at AS last_read
FROM (SELECT DISTINCT ON (source, ref) source, ref, status, reason, loaded_at FROM ops.load WHERE tool = 'pravosadie'
      ORDER BY source, ref, loaded_at DESC, load_id DESC) last
WHERE status IN ('held', 'rejected');
COMMENT ON VIEW pravosadie.source_problem IS 'Ресурсите, чийто последен прочит е задържан или отхвърлен.';
