-- The serving layer of Избори: the finished tables its pages read, and nothing else do they read.
-- It is filled only by a publication (db/publish/*.sql through pipeline.publish()) and points only to pub.*.
DO $$ BEGIN IF to_regnamespace('pub_izbori') IS NULL THEN CREATE SCHEMA pub_izbori; END IF; END $$;
COMMENT ON SCHEMA pub_izbori IS 'Избори, слой за показване.';

CREATE TABLE pub_izbori.election (
  election_code text NOT NULL,
  kind          text NOT NULL,
  held_on       date NOT NULL,
  round         integer NOT NULL,
  title_bg      text NOT NULL,
  results_url   text NOT NULL,
  export_url    text,
  note          text,
  is_imported   boolean NOT NULL,
  last_read     timestamptz,
  status        text,
  error         text,
  CONSTRAINT election_pk PRIMARY KEY (election_code)
);

CREATE TABLE pub_izbori.section (
  election_code     text NOT NULL,
  section_id        text NOT NULL,
  mir               text NOT NULL,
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
  CONSTRAINT section_election_fk FOREIGN KEY (election_code) REFERENCES pub_izbori.election (election_code) DEFERRABLE INITIALLY DEFERRED,
  CONSTRAINT section_ekatte_fk FOREIGN KEY (ekatte) REFERENCES pub.settlement (ekatte) DEFERRABLE INITIALLY DEFERRED,
  CONSTRAINT section_municipality_fk FOREIGN KEY (municipality_code) REFERENCES pub.municipality (municipality_code) DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX section_ekatte_idx ON pub_izbori.section (ekatte);
CREATE INDEX section_municipality_idx ON pub_izbori.section (election_code, municipality_code);

CREATE TABLE pub_izbori.party (
  election_code text NOT NULL,
  party_id      integer NOT NULL,
  party_name    text NOT NULL,
  party_no      integer,
  votes         integer NOT NULL,
  CONSTRAINT party_pk PRIMARY KEY (election_code, party_id),
  CONSTRAINT party_election_fk FOREIGN KEY (election_code) REFERENCES pub_izbori.election (election_code) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE pub_izbori.turnout (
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
  CONSTRAINT turnout_election_fk FOREIGN KEY (election_code) REFERENCES pub_izbori.election (election_code) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE pub_izbori.result (
  election_code text NOT NULL,
  level         text NOT NULL,
  place_code    text NOT NULL,
  party_id      integer NOT NULL,
  votes         integer NOT NULL,
  paper         integer NOT NULL,
  machine       integer NOT NULL,
  CONSTRAINT result_pk PRIMARY KEY (election_code, level, place_code, party_id),
  CONSTRAINT result_turnout_fk FOREIGN KEY (election_code, level, place_code) REFERENCES pub_izbori.turnout (election_code, level, place_code) DEFERRABLE INITIALLY DEFERRED,
  CONSTRAINT result_party_fk FOREIGN KEY (election_code, party_id) REFERENCES pub_izbori.party (election_code, party_id) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE pub_izbori.preference (
  election_code  text NOT NULL,
  mir            text NOT NULL,
  party_id       integer NOT NULL,
  candidate_no   integer NOT NULL,
  candidate_name pub.role_name,
  votes          integer NOT NULL,
  CONSTRAINT preference_pk PRIMARY KEY (election_code, mir, party_id, candidate_no),
  CONSTRAINT preference_party_fk FOREIGN KEY (election_code, party_id) REFERENCES pub_izbori.party (election_code, party_id) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE pub_izbori.signal (
  election_code text NOT NULL,
  section_id    text NOT NULL,
  kind          text NOT NULL,
  value         numeric NOT NULL,
  reference     numeric,
  CONSTRAINT signal_pk PRIMARY KEY (election_code, section_id, kind),
  CONSTRAINT signal_section_fk FOREIGN KEY (election_code, section_id) REFERENCES pub_izbori.section (election_code, section_id) DEFERRABLE INITIALLY DEFERRED
);

COMMENT ON TABLE pub_izbori.election IS 'Изборите и състоянието на четенето им.';
COMMENT ON TABLE pub_izbori.section IS 'Секциите с протоколите и гласовете им.';
COMMENT ON TABLE pub_izbori.party IS 'Партиите и коалициите на всеки избор.';
COMMENT ON TABLE pub_izbori.turnout IS 'Сборове по места.';
COMMENT ON TABLE pub_izbori.result IS 'Гласове по партия и място.';
COMMENT ON TABLE pub_izbori.preference IS 'Преференции по кандидат.';
COMMENT ON TABLE pub_izbori.signal IS 'Необичайни стойности, индикатори.';

-- The web role reads the serving layer only.
DO $$ BEGIN
  IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'izbori_web') THEN
    GRANT USAGE ON SCHEMA pub_izbori TO izbori_web;
    GRANT SELECT ON ALL TABLES IN SCHEMA pub_izbori TO izbori_web;
    ALTER DEFAULT PRIVILEGES IN SCHEMA pub_izbori GRANT SELECT ON TABLES TO izbori_web;
  END IF;
END $$;
