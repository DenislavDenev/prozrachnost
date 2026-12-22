CREATE TABLE partii_src.annual_list (
  load_id bigint NOT NULL REFERENCES ops.load,
  report_year integer NOT NULL,
  category text NOT NULL CHECK (category IN ('on_time','late','invalid','not_filed')),
  source_count integer NOT NULL CHECK (source_count >= 0),
  PRIMARY KEY (load_id, report_year, category)
);
COMMENT ON TABLE partii_src.annual_list IS 'Брояч и обхват на приетия списък с годишни отчети.';

CREATE TABLE partii_src.annual_report (
  load_id bigint NOT NULL,
  report_year integer NOT NULL,
  category text NOT NULL,
  report_id bigint NOT NULL CHECK (report_id > 0),
  party text NOT NULL,
  PRIMARY KEY (load_id, report_year, report_id),
  FOREIGN KEY (load_id, report_year, category) REFERENCES partii_src.annual_list
);
COMMENT ON TABLE partii_src.annual_report IS 'Източников номер и наименование на партията при всяко прието четене.';

CREATE VIEW partii.annual_report AS
SELECT a.report_year, a.category, r.report_id, r.party, l.loaded_at AS read_at
FROM partii_src.annual_list a JOIN partii_src.annual_report r USING (load_id, report_year, category)
JOIN ops.load l USING (load_id) WHERE l.is_current;
COMMENT ON VIEW partii.annual_report IS 'Редове по спазване на срока за отчитане от актуалното прието четене.';
COMMENT ON COLUMN partii.annual_report.report_year IS 'Годината на финансовия отчет.';
COMMENT ON COLUMN partii.annual_report.category IS 'Категорията, в която Сметната палата е поставила реда.';
COMMENT ON COLUMN partii.annual_report.report_id IS 'Номер на ред в регистъра за ГФО, без връзка с изборен участник.';
COMMENT ON COLUMN partii.annual_report.party IS 'Наименование според годишния регистър.';
COMMENT ON COLUMN partii.annual_report.read_at IS 'Моментът, в който тези данни са приети.';

CREATE TABLE pub_partii.annual_report (
  report_year integer NOT NULL,
  category text NOT NULL,
  report_id bigint NOT NULL,
  party text NOT NULL,
  read_at timestamptz NOT NULL,
  PRIMARY KEY (report_year, report_id)
);
COMMENT ON TABLE pub_partii.annual_report IS 'Публикуваните списъци с годишни отчети на партиите.';

CREATE TABLE pub_partii.annual_list (
  report_year integer NOT NULL,
  category text NOT NULL,
  source_count integer NOT NULL,
  read_at timestamptz NOT NULL,
  PRIMARY KEY (report_year, category)
);
COMMENT ON TABLE pub_partii.annual_list IS 'Проверени броячи на списъците, включително прочетените празни списъци.';
