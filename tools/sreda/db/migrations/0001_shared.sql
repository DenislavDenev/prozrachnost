-- Околна среда in the shared database: the landing zone sreda_src and the clean tables sreda.
-- The ledger (runs, files, loads, holds, changes, checks) is the shared schema ops; the places are core.*.
-- A correction never overwrites: the old row gets superseded_at and a new one is added. Nothing is deleted.
DO $$ BEGIN
  IF to_regnamespace('sreda_src') IS NULL THEN CREATE SCHEMA sreda_src; END IF;
  IF to_regnamespace('sreda') IS NULL THEN CREATE SCHEMA sreda; END IF;
END $$;
COMMENT ON SCHEMA sreda_src IS 'Околна среда, приемна зона: прочетеното от източниците, ред по ред.';
COMMENT ON SCHEMA sreda IS 'Околна среда: земетресения, горски пожари, гама фон и въздух.';

-- ---------------------------------------------------------------- landing

CREATE TABLE sreda_src.niggg_event (
  load_id  bigint NOT NULL,
  event_id bigint NOT NULL,
  occurred timestamptz NOT NULL,
  lat      numeric NOT NULL,
  lon      numeric NOT NULL,
  depth_km numeric NOT NULL,
  mag      numeric NOT NULL,
  region   text NOT NULL,
  CONSTRAINT niggg_event_pk PRIMARY KEY (load_id, event_id),
  CONSTRAINT niggg_event_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE sreda_src.niggg_event IS 'Събитията от data.xml на НИГГГ-БАН, както са в един прочит от архива.';

CREATE TABLE sreda_src.iag_row (
  load_id   bigint NOT NULL,
  month     date NOT NULL,
  row_key   text NOT NULL,
  fires     numeric,
  area_dka  numeric,
  crown_dka numeric,
  value     numeric,
  CONSTRAINT iag_row_pk PRIMARY KEY (load_id, row_key),
  CONSTRAINT iag_row_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE sreda_src.iag_row IS 'Таблиците на ИАГ за един месец: общият ред, редът на всяка област и всеки ред на разбивките.';
COMMENT ON COLUMN sreda_src.iag_row.row_key IS 'total, oblast:<код> или <разбивка>:<име>.';

CREATE TABLE sreda_src.gamma_row (
  load_id     bigint NOT NULL,
  network     text NOT NULL,
  row_no      integer NOT NULL,
  station     text NOT NULL,
  value_usvh  numeric,
  note        text,
  measured_at timestamptz NOT NULL,
  CONSTRAINT gamma_row_pk PRIMARY KEY (load_id, row_no),
  CONSTRAINT gamma_row_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE sreda_src.gamma_row IS 'Редовете на една таблица от бюлетина на АЯР.';

CREATE TABLE sreda_src.air_bulletin (
  load_id      bigint NOT NULL,
  day          date NOT NULL,
  dataset_uri  text NOT NULL,
  resource_uri text NOT NULL,
  CONSTRAINT air_bulletin_pk PRIMARY KEY (load_id),
  CONSTRAINT air_bulletin_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE sreda_src.air_bulletin IS 'Един дневен бюлетин на ИАОС от data.egov.bg.';

CREATE TABLE sreda_src.air_bulletin_row (
  load_id   bigint NOT NULL,
  station   text NOT NULL,
  pollutant text NOT NULL,
  averaging text NOT NULL,
  ratio     numeric NOT NULL,
  threshold numeric NOT NULL,
  unit      text NOT NULL,
  CONSTRAINT air_bulletin_row_pk PRIMARY KEY (load_id, station, pollutant, averaging),
  CONSTRAINT air_bulletin_row_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE sreda_src.air_bulletin_row IS 'Превишенията в един дневен бюлетин: колко пъти над нормата.';

CREATE TABLE sreda_src.air_stat_row (
  load_id      bigint NOT NULL,
  row_no       integer NOT NULL,
  period_from  date NOT NULL,
  period_to    date NOT NULL,
  pollutant    text NOT NULL,
  averaging    text NOT NULL,
  unit         text NOT NULL,
  station      text NOT NULL,
  metric       text NOT NULL,
  threshold    numeric,
  value        numeric,
  dataset_uri  text NOT NULL,
  resource_uri text NOT NULL,
  CONSTRAINT air_stat_row_pk PRIMARY KEY (load_id, row_no),
  CONSTRAINT air_stat_row_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE sreda_src.air_stat_row IS 'Редовете на една тримесечна таблица на ИАОС, по един за станция и показател. Ред без име на станция се пази тук и не се приема.';

-- ---------------------------------------------------------------- clean

CREATE TABLE sreda.quake (
  quake_id          bigint GENERATED ALWAYS AS IDENTITY,
  event_id          bigint NOT NULL,
  occurred_at       timestamptz NOT NULL,
  lat               numeric NOT NULL,
  lon               numeric NOT NULL,
  depth_km          numeric NOT NULL,
  mag               numeric NOT NULL,
  region            text NOT NULL,
  municipality_code text,
  map_x             numeric NOT NULL,
  map_y             numeric NOT NULL,
  load_id           bigint NOT NULL,
  first_seen_at     timestamptz NOT NULL DEFAULT now(),
  gone_at           timestamptz,
  superseded_at     timestamptz,
  CONSTRAINT quake_pk PRIMARY KEY (quake_id),
  CONSTRAINT quake_municipality_fk FOREIGN KEY (municipality_code) REFERENCES core.municipality (municipality_code),
  CONSTRAINT quake_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id),
  CONSTRAINT quake_place_ck CHECK (lat BETWEEN -90 AND 90 AND lon BETWEEN -180 AND 180 AND depth_km >= 0)
);
CREATE UNIQUE INDEX quake_current_uq ON sreda.quake (event_id) WHERE superseded_at IS NULL;
CREATE INDEX quake_time_idx ON sreda.quake (occurred_at) WHERE superseded_at IS NULL;
COMMENT ON TABLE sreda.quake IS 'Земетресенията, регистрирани от НИГГГ-БАН, натрупани от всички прочити на архива.';
COMMENT ON COLUMN sreda.quake.event_id IS 'Номерът на събитието в data.xml на НИГГГ.';
COMMENT ON COLUMN sreda.quake.occurred_at IS 'Часът на земетресението (източникът дава UTC).';
COMMENT ON COLUMN sreda.quake.mag IS 'Магнитуд, както го дава НИГГГ.';
COMMENT ON COLUMN sreda.quake.region IS 'Районът на английски, както го дава НИГГГ.';
COMMENT ON COLUMN sreda.quake.municipality_code IS 'Общината на епицентъра по опростените контури; NULL извън България.';
COMMENT ON COLUMN sreda.quake.map_x IS 'Положението върху равнината на картите (EPSG:3035, в единиците на app/static).';
COMMENT ON COLUMN sreda.quake.gone_at IS 'Кога събитието изчезна от източника, докато още трябваше да е в него (до 30 дни). По-старите излизат по правило.';
COMMENT ON COLUMN sreda.quake.superseded_at IS 'Кога НИГГГ даде други стойности за същото събитие. NULL: действащият ред.';

CREATE TABLE sreda.fire_month (
  fire_month_id bigint GENERATED ALWAYS AS IDENTITY,
  month         date NOT NULL,
  fires         integer NOT NULL,
  area_dka      numeric NOT NULL,
  crown_dka     numeric NOT NULL,
  load_id       bigint NOT NULL,
  first_seen_at timestamptz NOT NULL DEFAULT now(),
  superseded_at timestamptz,
  CONSTRAINT fire_month_pk PRIMARY KEY (fire_month_id),
  CONSTRAINT fire_month_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id),
  CONSTRAINT fire_month_ck CHECK (extract(day FROM month) = 1 AND fires >= 0 AND area_dka >= 0 AND crown_dka >= 0)
);
CREATE UNIQUE INDEX fire_month_current_uq ON sreda.fire_month (month) WHERE superseded_at IS NULL;
COMMENT ON TABLE sreda.fire_month IS 'Горските пожари по месеци, общо за страната, по ИАГ.';
COMMENT ON COLUMN sreda.fire_month.fires IS 'Брой пожари.';
COMMENT ON COLUMN sreda.fire_month.area_dka IS 'Опожарена площ в декари.';
COMMENT ON COLUMN sreda.fire_month.crown_dka IS 'От нея с върхов пожар, в декари.';

CREATE TABLE sreda.fire_oblast (
  fire_oblast_id bigint GENERATED ALWAYS AS IDENTITY,
  month          date NOT NULL,
  oblast_code    text NOT NULL,
  fires          integer NOT NULL,
  area_dka       numeric NOT NULL,
  crown_dka      numeric NOT NULL,
  load_id        bigint NOT NULL,
  first_seen_at  timestamptz NOT NULL DEFAULT now(),
  superseded_at  timestamptz,
  CONSTRAINT fire_oblast_pk PRIMARY KEY (fire_oblast_id),
  CONSTRAINT fire_oblast_oblast_fk FOREIGN KEY (oblast_code) REFERENCES core.oblast (oblast_code),
  CONSTRAINT fire_oblast_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id),
  CONSTRAINT fire_oblast_ck CHECK (fires >= 0 AND area_dka >= 0 AND crown_dka >= 0)
);
CREATE UNIQUE INDEX fire_oblast_current_uq ON sreda.fire_oblast (month, oblast_code) WHERE superseded_at IS NULL;
COMMENT ON TABLE sreda.fire_oblast IS 'Горските пожари по месеци и области. Само за месеците с пожари; сборът може да е малко под общия за страната (пожари без област в източника).';

CREATE TABLE sreda.fire_breakdown (
  fire_breakdown_id bigint GENERATED ALWAYS AS IDENTITY,
  month             date NOT NULL,
  section           text NOT NULL,
  category          text NOT NULL,
  value             numeric NOT NULL,
  load_id           bigint NOT NULL,
  first_seen_at     timestamptz NOT NULL DEFAULT now(),
  superseded_at     timestamptz,
  CONSTRAINT fire_breakdown_pk PRIMARY KEY (fire_breakdown_id),
  CONSTRAINT fire_breakdown_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id),
  CONSTRAINT fire_breakdown_section_ck CHECK (section IN ('vegetation', 'kind', 'ownership', 'cause')),
  CONSTRAINT fire_breakdown_value_ck CHECK (value >= 0)
);
CREATE UNIQUE INDEX fire_breakdown_current_uq ON sreda.fire_breakdown (month, section, category) WHERE superseded_at IS NULL;
COMMENT ON TABLE sreda.fire_breakdown IS 'Разбивките на ИАГ за месец: растителност, вид и собственост в декари, причини в брой пожари.';

CREATE TABLE sreda.gamma_reading (
  gamma_reading_id bigint GENERATED ALWAYS AS IDENTITY,
  measured_on      date NOT NULL,
  network          text NOT NULL,
  station          text NOT NULL,
  value_usvh       numeric,
  note             text,
  measured_at      timestamptz NOT NULL,
  load_id          bigint NOT NULL,
  first_seen_at    timestamptz NOT NULL DEFAULT now(),
  superseded_at    timestamptz,
  CONSTRAINT gamma_reading_pk PRIMARY KEY (gamma_reading_id),
  CONSTRAINT gamma_reading_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id),
  CONSTRAINT gamma_reading_network_ck CHECK (network IN ('national', 'kozloduy', 'sofia')),
  CONSTRAINT gamma_reading_value_ck CHECK (value_usvh > 0 OR (value_usvh IS NULL AND note IS NOT NULL))
);
CREATE UNIQUE INDEX gamma_reading_current_uq ON sreda.gamma_reading (measured_on, network, station) WHERE superseded_at IS NULL;
COMMENT ON TABLE sreda.gamma_reading IS 'Гама фонът по бюлетина на АЯР: осреднен за последните 24 часа, по станция и ден.';
COMMENT ON COLUMN sreda.gamma_reading.value_usvh IS 'Мощност на дозата в µSv/h; NULL, когато станцията няма стойност.';
COMMENT ON COLUMN sreda.gamma_reading.note IS 'Думата на източника вместо стойност („сервиз“, „#N/A“).';

CREATE TABLE sreda.air_day (
  air_day_id    bigint GENERATED ALWAYS AS IDENTITY,
  day           date NOT NULL,
  exceedances   integer NOT NULL,
  dataset_uri   text NOT NULL,
  resource_uri  text NOT NULL,
  load_id       bigint NOT NULL,
  first_seen_at timestamptz NOT NULL DEFAULT now(),
  superseded_at timestamptz,
  CONSTRAINT air_day_pk PRIMARY KEY (air_day_id),
  CONSTRAINT air_day_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id),
  CONSTRAINT air_day_ck CHECK (exceedances >= 0)
);
CREATE UNIQUE INDEX air_day_current_uq ON sreda.air_day (day) WHERE superseded_at IS NULL;
COMMENT ON TABLE sreda.air_day IS 'Дните с дневен бюлетин на ИАОС за въздуха. Ден с 0 превишения е ден, в който ИАОС е отчела, че няма; ден без ред е ден без бюлетин.';

CREATE TABLE sreda.air_exceedance (
  air_exceedance_id bigint GENERATED ALWAYS AS IDENTITY,
  day               date NOT NULL,
  station           text NOT NULL,
  pollutant         text NOT NULL,
  averaging         text NOT NULL,
  ratio             numeric NOT NULL,
  threshold         numeric NOT NULL,
  unit              text NOT NULL,
  load_id           bigint NOT NULL,
  first_seen_at     timestamptz NOT NULL DEFAULT now(),
  superseded_at     timestamptz,
  CONSTRAINT air_exceedance_pk PRIMARY KEY (air_exceedance_id),
  CONSTRAINT air_exceedance_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id),
  CONSTRAINT air_exceedance_ck CHECK (ratio > 0 AND threshold > 0 AND pollutant IN ('SO2', 'NO2', 'PM10', 'CO', 'O3'))
);
CREATE UNIQUE INDEX air_exceedance_current_uq ON sreda.air_exceedance (day, station, pollutant, averaging)
  WHERE superseded_at IS NULL;
COMMENT ON TABLE sreda.air_exceedance IS 'Превишенията на праговите стойности по станция и ден от дневния бюлетин на ИАОС.';
COMMENT ON COLUMN sreda.air_exceedance.averaging IS 'Средночасова (1h), средноденонощна (24h) или 8-часова (8h) норма: за SO2 бюлетинът има две.';
COMMENT ON COLUMN sreda.air_exceedance.ratio IS 'Колко пъти над прага е измереното (1,4 значи 40% над прага).';
COMMENT ON COLUMN sreda.air_exceedance.threshold IS 'Прагът, спрямо който е сметнато съотношението.';

CREATE TABLE sreda.air_stat (
  air_stat_id   bigint GENERATED ALWAYS AS IDENTITY,
  period_from   date NOT NULL,
  period_to     date NOT NULL,
  pollutant     text NOT NULL,
  averaging     text NOT NULL,
  unit          text NOT NULL,
  station       text NOT NULL,
  metric        text NOT NULL,
  threshold     numeric,
  value         numeric,
  dataset_uri   text NOT NULL,
  resource_uri  text NOT NULL,
  load_id       bigint NOT NULL,
  first_seen_at timestamptz NOT NULL DEFAULT now(),
  superseded_at timestamptz,
  CONSTRAINT air_stat_pk PRIMARY KEY (air_stat_id),
  CONSTRAINT air_stat_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id),
  CONSTRAINT air_stat_averaging_ck CHECK (averaging IN ('1h', '24h', '8h')),
  CONSTRAINT air_stat_period_ck CHECK (period_to > period_from)
);
CREATE UNIQUE INDEX air_stat_current_uq ON sreda.air_stat (period_from, period_to, pollutant, averaging, station, metric)
  WHERE superseded_at IS NULL;
COMMENT ON TABLE sreda.air_stat IS 'Тримесечните обобщения на ИАОС по станция и замърсител: брой данни, превишения, най-висока и средна стойност.';
COMMENT ON COLUMN sreda.air_stat.averaging IS 'Средночасови (1h), средноденонощни (24h) или 8-часови (8h) стойности.';
COMMENT ON COLUMN sreda.air_stat.metric IS 'hours, days, means_8h (брой данни), over, over_upper_assessment, over_info, over_alert, over_tolerance, days_over, max или mean.';
COMMENT ON COLUMN sreda.air_stat.threshold IS 'Прагът, за който се броят превишенията; NULL за брой данни, максимум и средна.';
COMMENT ON COLUMN sreda.air_stat.value IS 'NULL, когато източникът е оставил клетката празна.';

-- the last read of every source, in the words the sources page uses
CREATE VIEW sreda.source_state AS
SELECT DISTINCT ON (l.source) l.source, l.loaded_at AS last_read,
       (SELECT max(o.loaded_at) FROM ops.load o WHERE o.tool = l.tool AND o.source = l.source
          AND o.status IN ('loaded', 'confirmed', 'unchanged')) AS last_ok,
       CASE WHEN l.status IN ('loaded', 'confirmed', 'unchanged') THEN 'ok' WHEN l.status = 'held' THEN 'held' ELSE 'invalid' END AS status,
       l.reason AS error, l.rows
FROM ops.load l
WHERE l.tool = 'sreda'
ORDER BY l.source, l.loaded_at DESC, l.load_id DESC;
COMMENT ON VIEW sreda.source_state IS 'Последното четене на всеки източник: кога и с какъв резултат.';

CREATE VIEW sreda.source_problem AS
SELECT source, ref, CASE status WHEN 'held' THEN 'held' ELSE 'invalid' END AS status, reason AS error, loaded_at AS last_read
FROM (SELECT DISTINCT ON (source, ref) source, ref, status, reason, loaded_at FROM ops.load WHERE tool = 'sreda'
      ORDER BY source, ref, loaded_at DESC, load_id DESC) last
WHERE status IN ('held', 'rejected');
COMMENT ON VIEW sreda.source_problem IS 'Ресурсите, чийто последен прочит е задържан или отхвърлен.';
