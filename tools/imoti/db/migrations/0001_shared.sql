-- Имоти in the shared database: the landing zone imoti_src and the clean tables imoti.
-- The ledger (runs, files, loads, holds, changes, checks) is the shared schema ops; the places are core.*.
-- A correction never overwrites: the old row gets superseded_at and a new one is added.
DO $$ BEGIN
  IF to_regnamespace('imoti_src') IS NULL THEN CREATE SCHEMA imoti_src; END IF;
  IF to_regnamespace('imoti') IS NULL THEN CREATE SCHEMA imoti; END IF;
END $$;
COMMENT ON SCHEMA imoti_src IS 'Имоти, приемна зона: прочетеното от източниците.';
COMMENT ON SCHEMA imoti IS 'Имоти: брой вписани актове по месеци и общини и публичните продажби на ЧСИ.';

-- ---------------------------------------------------------------- landing

CREATE TABLE imoti_src.extract (
  load_id                bigint NOT NULL,
  month                  date NOT NULL,
  resource_uri           text NOT NULL,
  documents              integer NOT NULL,
  in_month               integer NOT NULL,
  other_month            integer NOT NULL,
  no_date                integer NOT NULL,
  multi_municipality     integer NOT NULL,
  no_municipality        integer NOT NULL,
  unmatched_municipality integer NOT NULL,
  identical              integer NOT NULL,
  CONSTRAINT extract_pk PRIMARY KEY (load_id),
  CONSTRAINT extract_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE imoti_src.extract IS 'Един прочетен месечен екстракт: всеки документ е в точно един от in_month, other_month и no_date.';

CREATE TABLE imoti_src.act_count (
  load_id           bigint NOT NULL,
  scope             text NOT NULL,
  municipality_code text NOT NULL,
  act_type_id       text NOT NULL,
  kinds             smallint NOT NULL,
  n                 integer NOT NULL,
  CONSTRAINT act_count_pk PRIMARY KEY (load_id, scope, municipality_code, act_type_id, kinds),
  CONSTRAINT act_count_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id),
  CONSTRAINT act_count_scope_ck CHECK (scope IN ('a', 'm'))
);
COMMENT ON TABLE imoti_src.act_count IS 'Брой актове от един екстракт: scope a за страната (всеки акт веднъж), m по общини.';

CREATE TABLE imoti_src.sale_row (
  load_id      bigint NOT NULL,
  id           integer NOT NULL,
  kind         text NOT NULL,
  area_m2      numeric,
  price        numeric(20,2) NOT NULL,
  currency     text NOT NULL,
  settlement   text,
  court        text NOT NULL,
  term_from    date NOT NULL,
  term_to      date NOT NULL,
  announce_at  timestamptz,
  published_at timestamptz NOT NULL,
  CONSTRAINT sale_row_pk PRIMARY KEY (load_id, id),
  CONSTRAINT sale_row_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE imoti_src.sale_row IS 'Обявите за публична продажба от един прочит. Без адрес и без име на изпълнител.';

-- ---------------------------------------------------------------- clean

CREATE TABLE imoti.act_type (
  act_type_id text NOT NULL,
  book        text NOT NULL,
  act_name    text NOT NULL,
  CONSTRAINT act_type_pk PRIMARY KEY (act_type_id)
);
COMMENT ON TABLE imoti.act_type IS 'Номенклатурата на видовете актове.';
COMMENT ON COLUMN imoti.act_type.act_type_id IS 'Код на вида акт.';
COMMENT ON COLUMN imoti.act_type.book IS 'Книга в регистъра.';
COMMENT ON COLUMN imoti.act_type.act_name IS 'Наименование на вида акт.';

CREATE TABLE imoti.month (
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
  superseded_at      timestamptz,
  loaded_at          timestamptz NOT NULL
);
CREATE UNIQUE INDEX month_current_uq ON imoti.month (month) WHERE superseded_at IS NULL;
COMMENT ON TABLE imoti.month IS 'Месеците от каталога на набора: прочетени (has_data) или без данни през API на портала.';
COMMENT ON COLUMN imoti.month.month IS 'Първият ден на месеца.';
COMMENT ON COLUMN imoti.month.resource_uri IS 'Ресурсът в data.egov.bg.';
COMMENT ON COLUMN imoti.month.has_data IS 'Има ли документи в отговора на портала.';
COMMENT ON COLUMN imoti.month.documents IS 'Всички документи в екстракта.';
COMMENT ON COLUMN imoti.month.in_month IS 'Актовете с дата в месеца: те се броят.';
COMMENT ON COLUMN imoti.month.other_month IS 'Документите с дата в друг месец.';
COMMENT ON COLUMN imoti.month.no_date IS 'Документите без дата.';
COMMENT ON COLUMN imoti.month.multi_municipality IS 'Актове с имоти в повече от една община.';
COMMENT ON COLUMN imoti.month.no_municipality IS 'Актове без известна община.';
COMMENT ON COLUMN imoti.month.identical IS 'Документи, еднакви по всички полета с друг в същия екстракт.';
COMMENT ON COLUMN imoti.month.superseded_at IS 'Кога редът е заменен с по-нов прочит.';
COMMENT ON COLUMN imoti.month.loaded_at IS 'Кога е зареден.';

CREATE TABLE imoti.act_count (
  month         date NOT NULL,
  act_type_id   text NOT NULL,
  kinds         smallint NOT NULL,
  n             integer NOT NULL,
  superseded_at timestamptz,
  CONSTRAINT act_count_type_fk FOREIGN KEY (act_type_id) REFERENCES imoti.act_type (act_type_id)
);
CREATE UNIQUE INDEX act_count_current_uq ON imoti.act_count (month, act_type_id, kinds) WHERE superseded_at IS NULL;
COMMENT ON TABLE imoti.act_count IS 'Актовете на месеца за страната по вид акт и видове имоти; всеки акт веднъж.';
COMMENT ON COLUMN imoti.act_count.month IS 'Месецът.';
COMMENT ON COLUMN imoti.act_count.act_type_id IS 'Вид акт.';
COMMENT ON COLUMN imoti.act_count.kinds IS 'Видовете имоти в акта като битове: 1 поземлен имот, 2 сграда, 4 самостоятелен обект.';
COMMENT ON COLUMN imoti.act_count.n IS 'Брой актове.';
COMMENT ON COLUMN imoti.act_count.superseded_at IS 'Кога редът е заменен.';

CREATE TABLE imoti.place_count (
  month             date NOT NULL,
  municipality_code text,
  act_type_id       text NOT NULL,
  kinds             smallint NOT NULL,
  n                 integer NOT NULL,
  superseded_at     timestamptz,
  CONSTRAINT place_count_type_fk FOREIGN KEY (act_type_id) REFERENCES imoti.act_type (act_type_id),
  CONSTRAINT place_count_municipality_fk FOREIGN KEY (municipality_code) REFERENCES core.municipality (municipality_code)
);
CREATE INDEX place_count_month_idx ON imoti.place_count (month) WHERE superseded_at IS NULL;
COMMENT ON TABLE imoti.place_count IS 'Актовете на месеца по общини: акт с имоти в две общини е по веднъж във всяка.';
COMMENT ON COLUMN imoti.place_count.month IS 'Месецът.';
COMMENT ON COLUMN imoti.place_count.municipality_code IS 'Общината; празно е „не е известна“.';
COMMENT ON COLUMN imoti.place_count.act_type_id IS 'Вид акт.';
COMMENT ON COLUMN imoti.place_count.kinds IS 'Видовете имоти на акта в тази община (битове, както в act_count).';
COMMENT ON COLUMN imoti.place_count.n IS 'Брой актове.';
COMMENT ON COLUMN imoti.place_count.superseded_at IS 'Кога редът е заменен.';

CREATE TABLE imoti.forced_sale (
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
  last_seen_at      timestamptz NOT NULL,
  gone_at           timestamptz,
  CONSTRAINT forced_sale_pk PRIMARY KEY (id),
  CONSTRAINT forced_sale_municipality_fk FOREIGN KEY (municipality_code) REFERENCES core.municipality (municipality_code)
);
COMMENT ON TABLE imoti.forced_sale IS 'Публичните продажби на недвижими имоти на частните съдебни изпълнители. Изчезнал запис получава gone_at.';
COMMENT ON COLUMN imoti.forced_sale.id IS 'Номер на обявата в sales.bcpea.org.';
COMMENT ON COLUMN imoti.forced_sale.kind IS 'Вид имот по обявата.';
COMMENT ON COLUMN imoti.forced_sale.area_m2 IS 'Площ в кв. м по обявата.';
COMMENT ON COLUMN imoti.forced_sale.price IS 'Начална цена.';
COMMENT ON COLUMN imoti.forced_sale.currency IS 'Валутата на цената, както е в обявата.';
COMMENT ON COLUMN imoti.forced_sale.settlement IS 'Населеното място, както е в обявата.';
COMMENT ON COLUMN imoti.forced_sale.municipality_code IS 'Общината, когато населеното място е еднозначно в областта на съда.';
COMMENT ON COLUMN imoti.forced_sale.court IS 'Окръжен съд.';
COMMENT ON COLUMN imoti.forced_sale.term_from IS 'Начало на срока за наддаване.';
COMMENT ON COLUMN imoti.forced_sale.term_to IS 'Край на срока.';
COMMENT ON COLUMN imoti.forced_sale.announce_at IS 'Кога се обявяват предложенията.';
COMMENT ON COLUMN imoti.forced_sale.published_at IS 'Кога е публикувана обявата.';
COMMENT ON COLUMN imoti.forced_sale.first_seen_at IS 'Първият прочит с обявата.';
COMMENT ON COLUMN imoti.forced_sale.last_seen_at IS 'Последният прочит с обявата.';
COMMENT ON COLUMN imoti.forced_sale.gone_at IS 'Кога обявата вече не е на сайта.';

CREATE VIEW imoti.source_state AS
SELECT DISTINCT ON (l.source) l.source, l.loaded_at AS last_read,
       (SELECT max(o.loaded_at) FROM ops.load o WHERE o.tool = l.tool AND o.source = l.source
          AND o.status IN ('loaded', 'confirmed', 'unchanged')) AS last_ok,
       CASE WHEN l.status IN ('loaded', 'confirmed', 'unchanged') THEN 'ok' WHEN l.status = 'held' THEN 'held' ELSE 'invalid' END AS status,
       l.reason AS error, l.rows
FROM ops.load l
WHERE l.tool = 'imoti'
ORDER BY l.source, l.loaded_at DESC, l.load_id DESC;
COMMENT ON VIEW imoti.source_state IS 'Последното четене на всеки източник.';

CREATE VIEW imoti.source_problem AS
SELECT source, ref, CASE status WHEN 'held' THEN 'held' ELSE 'invalid' END AS status, reason AS error, loaded_at AS last_read
FROM (SELECT DISTINCT ON (source, ref) source, ref, status, reason, loaded_at FROM ops.load WHERE tool = 'imoti'
      ORDER BY source, ref, loaded_at DESC, load_id DESC) last
WHERE status IN ('held', 'rejected');
COMMENT ON VIEW imoti.source_problem IS 'Ресурсите, чийто последен прочит е задържан или отхвърлен.';
