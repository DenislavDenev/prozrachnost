-- Енергия in the shared database: the landing zone energia_src and the clean tables energia.
-- The ledger (runs, files, loads, holds, changes, checks) is the shared schema ops.
-- A correction never overwrites: the old row gets superseded_at and a new one is added. Nothing is deleted.
DO $$ BEGIN
  IF to_regnamespace('energia_src') IS NULL THEN CREATE SCHEMA energia_src; END IF;
  IF to_regnamespace('energia') IS NULL THEN CREATE SCHEMA energia; END IF;
END $$;
COMMENT ON SCHEMA energia_src IS 'Енергия, приемна зона: прочетеното от източниците, ред по ред.';
COMMENT ON SCHEMA energia IS 'Енергия: товар и производство по часове и регулираната цена на газа.';

-- ---------------------------------------------------------------- landing

CREATE TABLE energia_src.load_row (
  load_id bigint NOT NULL,
  day     date NOT NULL,
  hour    smallint NOT NULL,
  mw      numeric NOT NULL,
  CONSTRAINT load_row_pk PRIMARY KEY (load_id, hour),
  CONSTRAINT load_row_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE energia_src.load_row IS 'Един ден от JSON на ЕСО: реализиран товар (източник eso-load) или прогноза (eso-forecast).';

CREATE TABLE energia_src.gen_row (
  load_id bigint NOT NULL,
  day     date NOT NULL,
  fuel    text NOT NULL,
  hour    smallint NOT NULL,
  mw      numeric,
  CONSTRAINT gen_row_pk PRIMARY KEY (load_id, fuel, hour),
  CONSTRAINT gen_row_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE energia_src.gen_row IS 'Производството по видове централи за един ден, както е на страницата на ЕСО. NULL: източникът няма стойност.';

CREATE TABLE energia_src.gas_row (
  load_id  bigint NOT NULL,
  month    date NOT NULL,
  eur_mwh  numeric NOT NULL,
  bgn_mwh  numeric,
  decision text NOT NULL,
  CONSTRAINT gas_row_pk PRIMARY KEY (load_id, month),
  CONSTRAINT gas_row_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE energia_src.gas_row IS 'Таблицата с цени на „Булгаргаз“ в един прочит.';

-- ---------------------------------------------------------------- clean

CREATE TABLE energia.fuel (
  fuel       text NOT NULL,
  name_bg    text NOT NULL,
  renewable  boolean NOT NULL,
  generation boolean NOT NULL,
  ord        smallint NOT NULL,
  CONSTRAINT fuel_pk PRIMARY KEY (fuel)
);
COMMENT ON TABLE energia.fuel IS 'Видовете централи на ЕСО. generation = false: батерии, които връщат вече произведен ток.';
INSERT INTO energia.fuel (fuel, name_bg, renewable, generation, ord) VALUES
  ('nuclear', 'АЕЦ', false, true, 1),
  ('tec_cond', 'Кондензационни ТЕЦ', false, true, 2),
  ('tec_heat', 'Топлофикационни ТЕЦ', false, true, 3),
  ('tec_factory', 'Заводски ТЕЦ', false, true, 4),
  ('hydro', 'ВЕЦ', true, true, 5),
  ('hydro_small', 'Малки ВЕЦ', true, true, 6),
  ('wind', 'Вятърни (ВяЕЦ)', true, true, 7),
  ('solar', 'Слънчеви (ФЕЦ)', true, true, 8),
  ('bio', 'На биомаса (Био ЕЦ)', true, true, 9),
  ('battery', 'Батерии, разреждане', false, false, 10);

CREATE FUNCTION energia.hours_in(day date) RETURNS integer LANGUAGE sql STABLE AS $$
  SELECT (extract(epoch FROM ((day + 1)::timestamp AT TIME ZONE 'Europe/Sofia') - (day::timestamp AT TIME ZONE 'Europe/Sofia')) / 3600)::integer
$$;
COMMENT ON FUNCTION energia.hours_in(date) IS 'Часовете на деня в България: 24, а 23 и 25 в двата дни на смяна на времето.';

CREATE TABLE energia.load_hour (
  load_hour_id  bigint GENERATED ALWAYS AS IDENTITY,
  day           date NOT NULL,
  hour          smallint NOT NULL,
  at            timestamptz NOT NULL,
  mw            numeric NOT NULL,
  suspect       boolean NOT NULL,
  load_id       bigint NOT NULL,
  first_seen_at timestamptz NOT NULL DEFAULT now(),
  superseded_at timestamptz,
  CONSTRAINT load_hour_pk PRIMARY KEY (load_hour_id),
  CONSTRAINT load_hour_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id),
  CONSTRAINT load_hour_ck CHECK (hour BETWEEN 1 AND 25)
);
CREATE UNIQUE INDEX load_hour_current_uq ON energia.load_hour (day, hour) WHERE superseded_at IS NULL;
COMMENT ON TABLE energia.load_hour IS 'Реализираният товар на страната по часове, по ЕСО (оперативни данни).';
COMMENT ON COLUMN energia.load_hour.hour IS 'Пореден час на деня от 1; at е началото му.';
COMMENT ON COLUMN energia.load_hour.mw IS 'Средна мощност за часа в MW, числено равна на MWh за часа.';
COMMENT ON COLUMN energia.load_hour.suspect IS 'Стойност извън възможното за страната (под 1500 или над 9000 MW): пази се, но не влиза в сборовете.';

CREATE TABLE energia.forecast_hour (
  forecast_hour_id bigint GENERATED ALWAYS AS IDENTITY,
  day              date NOT NULL,
  hour             smallint NOT NULL,
  at               timestamptz NOT NULL,
  mw               numeric NOT NULL,
  load_id          bigint NOT NULL,
  first_seen_at    timestamptz NOT NULL DEFAULT now(),
  superseded_at    timestamptz,
  CONSTRAINT forecast_hour_pk PRIMARY KEY (forecast_hour_id),
  CONSTRAINT forecast_hour_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id),
  CONSTRAINT forecast_hour_ck CHECK (hour BETWEEN 1 AND 25)
);
CREATE UNIQUE INDEX forecast_hour_current_uq ON energia.forecast_hour (day, hour) WHERE superseded_at IS NULL;
COMMENT ON TABLE energia.forecast_hour IS 'Прогнозата на товара по часове; за минал ден е последната, видяна преди него.';

CREATE TABLE energia.gen_hour (
  gen_hour_id   bigint GENERATED ALWAYS AS IDENTITY,
  day           date NOT NULL,
  hour          smallint NOT NULL,
  at            timestamptz NOT NULL,
  fuel          text NOT NULL,
  mw            numeric,
  load_id       bigint NOT NULL,
  first_seen_at timestamptz NOT NULL DEFAULT now(),
  superseded_at timestamptz,
  CONSTRAINT gen_hour_pk PRIMARY KEY (gen_hour_id),
  CONSTRAINT gen_hour_fuel_fk FOREIGN KEY (fuel) REFERENCES energia.fuel (fuel),
  CONSTRAINT gen_hour_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id),
  CONSTRAINT gen_hour_ck CHECK (hour BETWEEN 1 AND 25)
);
CREATE UNIQUE INDEX gen_hour_current_uq ON energia.gen_hour (day, fuel, hour) WHERE superseded_at IS NULL;
COMMENT ON TABLE energia.gen_hour IS 'Производството по часове и вид централа, по ЕСО. Отрицателна стойност е данна; NULL е липсваща.';

CREATE TABLE energia.gas_price (
  gas_price_id  bigint GENERATED ALWAYS AS IDENTITY,
  month         date NOT NULL,
  eur_mwh       numeric NOT NULL,
  bgn_mwh       numeric,
  decision      text NOT NULL,
  load_id       bigint NOT NULL,
  first_seen_at timestamptz NOT NULL DEFAULT now(),
  superseded_at timestamptz,
  CONSTRAINT gas_price_pk PRIMARY KEY (gas_price_id),
  CONSTRAINT gas_price_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id),
  CONSTRAINT gas_price_ck CHECK (extract(day FROM month) = 1 AND eur_mwh > 0)
);
CREATE UNIQUE INDEX gas_price_current_uq ON energia.gas_price (month) WHERE superseded_at IS NULL;
COMMENT ON TABLE energia.gas_price IS 'Регулираната цена, по която „Булгаргаз“ продава на крайните снабдители и топлофикациите, без акциз и ДДС.';
COMMENT ON COLUMN energia.gas_price.bgn_mwh IS 'Цената в левове, когато източникът я дава (до август 2026).';

-- the last read of every source, in the words the sources page uses
CREATE VIEW energia.source_state AS
SELECT DISTINCT ON (l.source) l.source, l.loaded_at AS last_read,
       (SELECT max(o.loaded_at) FROM ops.load o WHERE o.tool = l.tool AND o.source = l.source
          AND o.status IN ('loaded', 'confirmed', 'unchanged')) AS last_ok,
       CASE WHEN l.status IN ('loaded', 'confirmed', 'unchanged') THEN 'ok' WHEN l.status = 'held' THEN 'held' ELSE 'invalid' END AS status,
       l.reason AS error, l.rows
FROM ops.load l
WHERE l.tool = 'energia'
ORDER BY l.source, l.loaded_at DESC, l.load_id DESC;
COMMENT ON VIEW energia.source_state IS 'Последното четене на всеки източник: кога и с какъв резултат.';

CREATE VIEW energia.source_problem AS
SELECT source, ref, CASE status WHEN 'held' THEN 'held' ELSE 'invalid' END AS status, reason AS error, loaded_at AS last_read
FROM (SELECT DISTINCT ON (source, ref) source, ref, status, reason, loaded_at FROM ops.load WHERE tool = 'energia'
      ORDER BY source, ref, loaded_at DESC, load_id DESC) last
WHERE status IN ('held', 'rejected');
COMMENT ON VIEW energia.source_problem IS 'Ресурсите, чийто последен прочит е задържан или отхвърлен.';
