-- Избори in the shared database: the landing zone izbori_src (the rows of the export of ЦИК, one election per load)
-- and the clean tables izbori, rebuilt for one election from its current load in one transaction.
-- The ledger (runs, files, loads, holds, changes, checks) is the shared schema ops; the places are core.*.
DO $$ BEGIN
  IF to_regnamespace('izbori_src') IS NULL THEN CREATE SCHEMA izbori_src; END IF;
  IF to_regnamespace('izbori') IS NULL THEN CREATE SCHEMA izbori; END IF;
END $$;
COMMENT ON SCHEMA izbori_src IS 'Избори, приемна зона: файловете за повторно ползване на ЦИК, ред по ред.';
COMMENT ON SCHEMA izbori IS 'Избори: секции, протоколи, гласове, преференции и изчислените от тях.';

-- ---------------------------------------------------------------- landing

CREATE TABLE izbori_src.section (
  load_id         bigint NOT NULL,
  section_id      text NOT NULL,
  rik             text NOT NULL,
  area            text,
  ekatte          text,
  place           text NOT NULL,
  address         text,
  abroad          boolean NOT NULL,
  mobile          boolean NOT NULL,
  ship            boolean NOT NULL,
  machines        integer,
  form            text NOT NULL,
  voters_list     integer,
  added           integer,
  voted           integer,
  invalid_paper   integer,
  invalid_machine integer,
  none_paper      integer,
  none_machine    integer,
  valid_paper     integer,
  valid_machine   integer,
  votes           jsonb NOT NULL,
  mismatch        boolean NOT NULL,
  CONSTRAINT section_pk PRIMARY KEY (load_id, section_id),
  CONSTRAINT section_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE izbori_src.section IS 'Една секция в един архив на ЦИК: мястото, протоколът ѝ и гласовете по номер на партия [общо, хартия, машина].';

CREATE TABLE izbori_src.party (
  load_id    bigint NOT NULL,
  rik        text NOT NULL,
  party_no   integer NOT NULL,
  party_name text NOT NULL,
  CONSTRAINT party_pk PRIMARY KEY (load_id, rik, party_no),
  CONSTRAINT party_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE izbori_src.party IS 'Партиите, коалициите и инициативните комитети: националният списък (rik е празен) и списъците на РИК.';

CREATE TABLE izbori_src.candidate (
  load_id        bigint NOT NULL,
  rik            text NOT NULL,
  party_no       integer NOT NULL,
  candidate_no   integer NOT NULL,
  candidate_name core.person_name NOT NULL,
  CONSTRAINT candidate_pk PRIMARY KEY (load_id, rik, party_no, candidate_no),
  CONSTRAINT candidate_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE izbori_src.candidate IS 'Кандидатите в листите, както ги публикува ЦИК.';

CREATE TABLE izbori_src.preference (
  load_id      bigint NOT NULL,
  rik          text NOT NULL,
  party_no     integer NOT NULL,
  candidate_no integer NOT NULL,
  votes        integer NOT NULL,
  CONSTRAINT preference_pk PRIMARY KEY (load_id, rik, party_no, candidate_no),
  CONSTRAINT preference_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE izbori_src.preference IS 'Преференциите, събрани по РИК, партия и номер в листата (редовете по секции остават в суровия архив).';

-- ---------------------------------------------------------------- clean

CREATE TABLE izbori.election (
  election_code text NOT NULL,
  kind          text NOT NULL,
  held_on       date NOT NULL,
  round         integer NOT NULL,
  title_bg      text NOT NULL,
  results_url   text NOT NULL,
  export_url    text,
  note          text,
  is_imported   boolean NOT NULL,
  CONSTRAINT election_pk PRIMARY KEY (election_code),
  CONSTRAINT election_kind_ck CHECK (kind IN ('ns', 'pvr', 'ep', 'mi', 'chmi'))
);
COMMENT ON TABLE izbori.election IS 'Изборите, от db/ref/elections.csv: кои са прочетени и кои не, и защо.';

CREATE TABLE izbori.section (
  election_code     text NOT NULL,
  section_id        text NOT NULL,
  mir               text NOT NULL,
  rik               text NOT NULL,
  area              text,
  ekatte            text,
  source_ekatte     text,
  municipality_code text,
  place             text NOT NULL,
  address           text,
  abroad            boolean NOT NULL,
  mobile            boolean NOT NULL,
  ship              boolean NOT NULL,
  machines          integer,
  form              text NOT NULL,
  voters_list       integer,
  added             integer,
  voted             integer,
  invalid           integer,
  none_support      integer,
  valid_votes       integer NOT NULL,
  paper_votes       integer NOT NULL,
  machine_votes     integer NOT NULL,
  votes             jsonb NOT NULL,
  mismatch          boolean NOT NULL,
  CONSTRAINT section_pk PRIMARY KEY (election_code, section_id),
  CONSTRAINT section_election_fk FOREIGN KEY (election_code) REFERENCES izbori.election (election_code),
  CONSTRAINT section_ekatte_fk FOREIGN KEY (ekatte) REFERENCES core.settlement (ekatte),
  CONSTRAINT section_municipality_fk FOREIGN KEY (municipality_code) REFERENCES core.municipality (municipality_code),
  CONSTRAINT section_abroad_ck CHECK (NOT abroad OR (ekatte IS NULL AND municipality_code IS NULL))
);
CREATE INDEX section_ekatte_idx ON izbori.section (ekatte);
CREATE INDEX section_municipality_idx ON izbori.section (municipality_code);
COMMENT ON TABLE izbori.section IS 'Секция в едни избори: мястото по ЕКАТТЕ, протоколът и гласовете по номер на партия в изборите [общо, хартия, машина].';
COMMENT ON COLUMN izbori.section.source_ekatte IS 'Кодът на населеното място, както го пише ЦИК. ekatte е същият код, когато го има в регистъра (кварталите на София са с кодове, които ги няма там).';

CREATE TABLE izbori.party (
  election_code text NOT NULL,
  party_id      integer NOT NULL,
  party_name    text NOT NULL,
  party_no      integer,
  votes         integer NOT NULL,
  CONSTRAINT party_pk PRIMARY KEY (election_code, party_id),
  CONSTRAINT party_election_fk FOREIGN KEY (election_code) REFERENCES izbori.election (election_code)
);
COMMENT ON TABLE izbori.party IS 'Партиите и коалициите в едни избори по име; party_id е мястото по брой гласове.';

CREATE TABLE izbori.turnout (
  election_code text NOT NULL,
  level         text NOT NULL,
  place_code    text NOT NULL,
  sections      integer NOT NULL,
  voters_list   integer,
  added         integer,
  voted         integer,
  invalid       integer,
  none_support  integer,
  valid_votes   integer NOT NULL,
  CONSTRAINT turnout_pk PRIMARY KEY (election_code, level, place_code),
  CONSTRAINT turnout_election_fk FOREIGN KEY (election_code) REFERENCES izbori.election (election_code),
  CONSTRAINT turnout_level_ck CHECK (level IN ('total', 'bg', 'abroad', 'mir', 'oblast', 'municipality'))
);
COMMENT ON TABLE izbori.turnout IS 'Сборове по страна, чужбина, многомандатен район, област и община.';

CREATE TABLE izbori.result (
  election_code text NOT NULL,
  level         text NOT NULL,
  place_code    text NOT NULL,
  party_id      integer NOT NULL,
  votes         integer NOT NULL,
  paper         integer NOT NULL,
  machine       integer NOT NULL,
  CONSTRAINT result_pk PRIMARY KEY (election_code, level, place_code, party_id),
  CONSTRAINT result_turnout_fk FOREIGN KEY (election_code, level, place_code) REFERENCES izbori.turnout (election_code, level, place_code),
  CONSTRAINT result_party_fk FOREIGN KEY (election_code, party_id) REFERENCES izbori.party (election_code, party_id)
);
COMMENT ON TABLE izbori.result IS 'Гласовете по партия за същите места като в izbori.turnout.';

CREATE TABLE izbori.preference (
  election_code  text NOT NULL,
  rik            text NOT NULL,
  party_id       integer NOT NULL,
  candidate_no   integer NOT NULL,
  candidate_name core.person_name,
  votes          integer NOT NULL,
  CONSTRAINT preference_pk PRIMARY KEY (election_code, rik, party_id, candidate_no),
  CONSTRAINT preference_party_fk FOREIGN KEY (election_code, party_id) REFERENCES izbori.party (election_code, party_id)
);
COMMENT ON TABLE izbori.preference IS 'Преференциите по кандидат и РИК.';

CREATE TABLE izbori.signal (
  election_code text NOT NULL,
  section_id    text NOT NULL,
  kind          text NOT NULL,
  value         numeric NOT NULL,
  reference     numeric,
  CONSTRAINT signal_pk PRIMARY KEY (election_code, section_id, kind),
  CONSTRAINT signal_section_fk FOREIGN KEY (election_code, section_id) REFERENCES izbori.section (election_code, section_id),
  CONSTRAINT signal_kind_ck CHECK (kind IN ('one_party', 'invalid', 'turnout_jump', 'paper_machine', 'protocol'))
);
COMMENT ON TABLE izbori.signal IS 'Необичайни стойности по формулите от страницата „Как работи“. Индикатори, не присъди.';

-- the last read of every source, in the words the sources page uses
CREATE VIEW izbori.source_state AS
SELECT DISTINCT ON (l.source) l.source, l.loaded_at AS last_read,
       (SELECT max(o.loaded_at) FROM ops.load o WHERE o.tool = l.tool AND o.source = l.source
          AND o.status IN ('loaded', 'confirmed', 'unchanged')) AS last_ok,
       CASE WHEN l.status IN ('loaded', 'confirmed', 'unchanged') THEN 'ok' WHEN l.status = 'held' THEN 'held' ELSE 'invalid' END AS status,
       l.reason AS error, l.rows
FROM ops.load l
WHERE l.tool = 'izbori'
ORDER BY l.source, l.loaded_at DESC, l.load_id DESC;
COMMENT ON VIEW izbori.source_state IS 'Последното четене на всеки източник: кога и с какъв резултат.';

CREATE VIEW izbori.election_state AS
SELECT DISTINCT ON (ref) ref AS election_code, loaded_at AS last_read, reason AS error,
       CASE WHEN status IN ('loaded', 'confirmed', 'unchanged') THEN 'ok' WHEN status = 'held' THEN 'held' ELSE 'invalid' END AS status
FROM ops.load WHERE tool = 'izbori' AND source = 'cik'
ORDER BY ref, loaded_at DESC, load_id DESC;
COMMENT ON VIEW izbori.election_state IS 'Последното четене на архива на всеки избор.';
