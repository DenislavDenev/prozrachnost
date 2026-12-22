CREATE TABLE partii_src.court_party (
  load_id bigint REFERENCES ops.load,
  case_year integer NOT NULL,
  case_number integer NOT NULL,
  party text NOT NULL,
  registered_on date NOT NULL,
  statute_url text NOT NULL,
  PRIMARY KEY (load_id, case_year, case_number)
);
COMMENT ON TABLE partii_src.court_party IS 'Публични данни за регистрацията при всяко прието четене на СГС.';

CREATE VIEW partii.court_party AS
SELECT c.case_year, c.case_number, c.party, c.registered_on, c.statute_url, l.loaded_at AS read_at
FROM partii_src.court_party c JOIN ops.load l USING (load_id) WHERE l.is_current;
COMMENT ON VIEW partii.court_party IS 'Действащият списък от последното прието четене на съдебния регистър.';
COMMENT ON COLUMN partii.court_party.case_year IS 'Година на фирменото дело.';
COMMENT ON COLUMN partii.court_party.case_number IS 'Номер на фирменото дело в годината.';
COMMENT ON COLUMN partii.court_party.party IS 'Наименование по регистъра на СГС.';
COMMENT ON COLUMN partii.court_party.registered_on IS 'Дата на регистрация според СГС.';
COMMENT ON COLUMN partii.court_party.statute_url IS 'Уставът, към който сочи съдебният регистър.';
COMMENT ON COLUMN partii.court_party.read_at IS 'Моментът на приемане на данните.';

CREATE TABLE pub_partii.court_party (
  case_year integer NOT NULL, case_number integer NOT NULL, party text NOT NULL,
  registered_on date NOT NULL, statute_url text NOT NULL, read_at timestamptz NOT NULL,
  PRIMARY KEY (case_year, case_number)
);
COMMENT ON TABLE pub_partii.court_party IS 'Публикуваните регистрации на политически партии при СГС.';
