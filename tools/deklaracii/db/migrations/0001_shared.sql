-- Декларации in the shared database: the landing zone deklaracii_src and the clean tables deklaracii.
-- A correction never overwrites: a declaration that changes gets a new row and the old one superseded_at; a line that
-- leaves a list gets gone_at. Nothing is deleted.
-- The only name of a person kept is the declarant's, in the public office the register lists them in.
DO $$ BEGIN
  IF to_regnamespace('deklaracii_src') IS NULL THEN CREATE SCHEMA deklaracii_src; END IF;
  IF to_regnamespace('deklaracii') IS NULL THEN CREATE SCHEMA deklaracii; END IF;
END $$;
COMMENT ON SCHEMA deklaracii_src IS 'Декларации, приемна зона: прочетеното от регистъра.';
COMMENT ON SCHEMA deklaracii IS 'Декларации на лицата на публични длъжности.';

-- ---------------------------------------------------------------- landing

CREATE TABLE deklaracii_src.list_entry (
  load_id       bigint NOT NULL,
  row_key       text NOT NULL,
  year          integer NOT NULL,
  main_category text,
  category      text NOT NULL,
  institution   text NOT NULL,
  person_first  boolean NOT NULL,
  declarant     core.person_name NOT NULL,
  position      text NOT NULL,
  xml_file      text,
  sent          boolean,
  title         text,
  listed        boolean NOT NULL,
  seq           integer NOT NULL,
  CONSTRAINT list_entry_pk PRIMARY KEY (load_id, row_key),
  CONSTRAINT list_entry_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE deklaracii_src.list_entry IS 'Редовете на един list.xml: всяка декларация и всяка длъжност без декларация.';

CREATE TABLE deklaracii_src.declaration (
  load_id        bigint NOT NULL,
  year           integer NOT NULL,
  xml_file       text NOT NULL,
  form           text NOT NULL,
  export_version text NOT NULL,
  declarant      core.person_name NOT NULL,
  work           text,
  position       text,
  entry_number   text,
  entry_date     date,
  decl_type      text,
  decl_year      integer,
  decl_date      date,
  reversal       boolean NOT NULL,
  control_hash   text,
  CONSTRAINT declaration_pk PRIMARY KEY (load_id),
  CONSTRAINT declaration_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
COMMENT ON TABLE deklaracii_src.declaration IS 'Заглавната част на една декларация. ЕГН, паспорт, адрес, телефон и имената на близките не се четат.';

CREATE TABLE deklaracii_src.decl_table (
  load_id     bigint NOT NULL,
  table_num   text NOT NULL,
  section     text NOT NULL,
  description text NOT NULL,
  declared    boolean NOT NULL,
  disabled    boolean NOT NULL,
  CONSTRAINT decl_table_pk PRIMARY KEY (load_id, table_num),
  CONSTRAINT decl_table_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);

CREATE TABLE deklaracii_src.item (
  load_id             bigint NOT NULL,
  table_num           text NOT NULL,
  row_no              integer NOT NULL,
  group_label         text,
  kind                text,
  make                text,
  municipality_code   text,
  municipality_name   text,
  area                numeric(20,4),
  area_unit           text,
  built_m2            numeric(20,4),
  year_acquired       integer,
  belongs_to          text,
  share               text,
  amount              numeric(20,2),
  currency            text,
  equivalent          numeric(20,2),
  equivalent_currency text,
  family_amount       numeric(20,2),
  basis               text,
  origin              text,
  interest_pct        numeric(7,4),
  in_bg               boolean,
  abroad              boolean,
  company_name        text,
  declared_eik        text,
  role                text,
  holdings            numeric(20,4),
  party               text,
  party_name          text,
  by_declarant        boolean,
  for_declarant       boolean,
  by_family           boolean,
  for_family          boolean,
  third_parties       integer,
  unreadable          integer NOT NULL,
  CONSTRAINT item_pk PRIMARY KEY (load_id, table_num, row_no),
  CONSTRAINT item_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id),
  CONSTRAINT item_belongs_ck CHECK (belongs_to IN ('declarant', 'family'))
);
COMMENT ON TABLE deklaracii_src.item IS 'Един попълнен ред от таблица на декларация: само числа, думи от затворен списък и имена на юридически лица.';

-- ---------------------------------------------------------------- clean

CREATE TABLE deklaracii.entry (
  entry_id      bigint GENERATED ALWAYS AS IDENTITY,
  year          integer NOT NULL,
  main_category text,
  category      text NOT NULL,
  institution   text NOT NULL,
  person_first  boolean NOT NULL,
  declarant     pub.role_name NOT NULL,
  position      text NOT NULL,
  xml_file      text,
  sent          boolean,
  title         text,
  listed        boolean NOT NULL,
  seq           integer NOT NULL,
  load_id       bigint NOT NULL,
  first_seen_at timestamptz NOT NULL DEFAULT now(),
  gone_at       timestamptz,
  CONSTRAINT entry_pk PRIMARY KEY (entry_id),
  CONSTRAINT entry_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
CREATE UNIQUE INDEX entry_natural_uq ON deklaracii.entry (year, category, institution, declarant, position, COALESCE(xml_file, ''), seq);
CREATE INDEX entry_file_idx ON deklaracii.entry (year, xml_file) WHERE gone_at IS NULL;
COMMENT ON TABLE deklaracii.entry IS 'Редовете на годишните списъци на регистъра. Хората не се свързват по име.';
COMMENT ON COLUMN deklaracii.entry.entry_id IS 'Номер на реда, не на човека.';
COMMENT ON COLUMN deklaracii.entry.year IS 'Годината на списъка в регистъра.';
COMMENT ON COLUMN deklaracii.entry.main_category IS 'Голямата група в списъка, ако е назована.';
COMMENT ON COLUMN deklaracii.entry.category IS 'Категорията длъжност в списъка.';
COMMENT ON COLUMN deklaracii.entry.institution IS 'Институцията в списъка.';
COMMENT ON COLUMN deklaracii.entry.person_first IS 'Първият ред на лицето в списъка: за броя на лицата.';
COMMENT ON COLUMN deklaracii.entry.declarant IS 'Лицето на публичната длъжност, както го изписва регистърът.';
COMMENT ON COLUMN deklaracii.entry.position IS 'Длъжността в списъка.';
COMMENT ON COLUMN deklaracii.entry.xml_file IS 'Файлът на декларацията; NULL, когато списъкът не сочи файл.';
COMMENT ON COLUMN deklaracii.entry.sent IS 'Полето Sent на списъка, както е; значението му не е описано от източника.';
COMMENT ON COLUMN deklaracii.entry.title IS 'Надписът на декларацията в списъка.';
COMMENT ON COLUMN deklaracii.entry.listed IS 'false: длъжността е в списъка без декларация под нея.';
COMMENT ON COLUMN deklaracii.entry.seq IS 'Пореден номер сред еднаквите редове.';
COMMENT ON COLUMN deklaracii.entry.load_id IS 'Четенето, което за последно е видяло реда.';
COMMENT ON COLUMN deklaracii.entry.first_seen_at IS 'Кога редът е видян за пръв път.';
COMMENT ON COLUMN deklaracii.entry.gone_at IS 'Кога редът е изчезнал от списъка.';

CREATE TABLE deklaracii.declaration (
  declaration_id bigint GENERATED ALWAYS AS IDENTITY,
  year           integer NOT NULL,
  xml_file       text NOT NULL,
  form           text NOT NULL,
  declarant      pub.role_name NOT NULL,
  work           text,
  position       text,
  entry_number   text,
  entry_date     date,
  decl_type      text,
  decl_year      integer,
  decl_date      date,
  reversal       boolean NOT NULL,
  control_hash   text,
  load_id        bigint NOT NULL,
  read_at        timestamptz NOT NULL,
  superseded_at  timestamptz,
  CONSTRAINT declaration_pk PRIMARY KEY (declaration_id),
  CONSTRAINT declaration_load_fk FOREIGN KEY (load_id) REFERENCES ops.load (load_id)
);
CREATE UNIQUE INDEX declaration_current_uq ON deklaracii.declaration (year, xml_file) WHERE superseded_at IS NULL;
COMMENT ON TABLE deklaracii.declaration IS 'Заглавната част на прочетените декларации; предишните версии остават.';
COMMENT ON COLUMN deklaracii.declaration.declaration_id IS 'Номер на версията.';
COMMENT ON COLUMN deklaracii.declaration.year IS 'Годината на списъка, от който е файлът.';
COMMENT ON COLUMN deklaracii.declaration.xml_file IS 'Файлът в регистъра.';
COMMENT ON COLUMN deklaracii.declaration.form IS 'Формулярът: PublicPerson (имущество), PublicPersonDekl2 и Dekl3 (интереси).';
COMMENT ON COLUMN deklaracii.declaration.declarant IS 'Декларатор.';
COMMENT ON COLUMN deklaracii.declaration.work IS 'Месторабота.';
COMMENT ON COLUMN deklaracii.declaration.position IS 'Длъжност.';
COMMENT ON COLUMN deklaracii.declaration.entry_number IS 'Входящ номер.';
COMMENT ON COLUMN deklaracii.declaration.entry_date IS 'Дата на вписване.';
COMMENT ON COLUMN deklaracii.declaration.decl_type IS 'annual, entry (при встъпване) или vacate (при освобождаване).';
COMMENT ON COLUMN deklaracii.declaration.decl_year IS 'Годината, за която е декларацията.';
COMMENT ON COLUMN deklaracii.declaration.decl_date IS 'Дата на подаване.';
COMMENT ON COLUMN deklaracii.declaration.reversal IS 'Поправителна декларация.';
COMMENT ON COLUMN deklaracii.declaration.control_hash IS 'Контролното число на регистъра.';
COMMENT ON COLUMN deklaracii.declaration.load_id IS 'Четенето.';
COMMENT ON COLUMN deklaracii.declaration.read_at IS 'Кога е прочетена.';
COMMENT ON COLUMN deklaracii.declaration.superseded_at IS 'Кога е заменена от нова версия на същия файл.';

CREATE TABLE deklaracii.decl_table (
  declaration_id bigint NOT NULL,
  table_num      text NOT NULL,
  section        text NOT NULL,
  description    text NOT NULL,
  declared       boolean NOT NULL,
  disabled       boolean NOT NULL,
  CONSTRAINT decl_table_pk PRIMARY KEY (declaration_id, table_num),
  CONSTRAINT decl_table_declaration_fk FOREIGN KEY (declaration_id) REFERENCES deklaracii.declaration (declaration_id)
);
COMMENT ON TABLE deklaracii.decl_table IS 'Таблиците на една декларация и дали в тях има нещо за деклариране.';
COMMENT ON COLUMN deklaracii.decl_table.declaration_id IS 'Декларацията.';
COMMENT ON COLUMN deklaracii.decl_table.table_num IS 'Номерът на таблицата във формуляра.';
COMMENT ON COLUMN deklaracii.decl_table.section IS 'Какво съдържа (имоти, МПС, сметки ...).';
COMMENT ON COLUMN deklaracii.decl_table.description IS 'Заглавието на таблицата във формуляра.';
COMMENT ON COLUMN deklaracii.decl_table.declared IS 'false: „нямам нищо за деклариране“.';
COMMENT ON COLUMN deklaracii.decl_table.disabled IS 'Таблицата не се попълва за този вид декларация.';

CREATE TABLE deklaracii.item (
  declaration_id      bigint NOT NULL,
  table_num           text NOT NULL,
  row_no              integer NOT NULL,
  group_label         text,
  kind                text,
  make                text,
  municipality_code   text,
  area                numeric(20,4),
  area_unit           text,
  built_m2            numeric(20,4),
  year_acquired       integer,
  belongs_to          text,
  share               text,
  amount              numeric(20,2),
  currency            text,
  equivalent          numeric(20,2),
  equivalent_currency text,
  family_amount       numeric(20,2),
  basis               text,
  origin              text,
  interest_pct        numeric(7,4),
  in_bg               boolean,
  abroad              boolean,
  company_name        text,
  declared_eik        text,
  company_eik         text,
  role                text,
  holdings            numeric(20,4),
  party               text,
  party_name          text,
  by_declarant        boolean,
  for_declarant       boolean,
  by_family           boolean,
  for_family          boolean,
  third_parties       integer,
  unreadable          integer NOT NULL,
  CONSTRAINT item_pk PRIMARY KEY (declaration_id, table_num, row_no),
  CONSTRAINT item_table_fk FOREIGN KEY (declaration_id, table_num) REFERENCES deklaracii.decl_table (declaration_id, table_num),
  CONSTRAINT item_municipality_fk FOREIGN KEY (municipality_code) REFERENCES core.municipality (municipality_code),
  CONSTRAINT item_org_fk FOREIGN KEY (company_eik) REFERENCES core.org (eik)
);
COMMENT ON TABLE deklaracii.item IS 'Декларираното, ред по ред. Сумите са в оригиналната валута и не се събират между валути.';
COMMENT ON COLUMN deklaracii.item.declaration_id IS 'Декларацията.';
COMMENT ON COLUMN deklaracii.item.table_num IS 'Таблицата във формуляра.';
COMMENT ON COLUMN deklaracii.item.row_no IS 'Пореден номер на попълнения ред.';
COMMENT ON COLUMN deklaracii.item.group_label IS 'Подзаглавието от формуляра над реда.';
COMMENT ON COLUMN deklaracii.item.kind IS 'Вид, от затворен списък; за доходите и редът от формуляра.';
COMMENT ON COLUMN deklaracii.item.make IS 'Марка на превозното средство от затворен списък.';
COMMENT ON COLUMN deklaracii.item.municipality_code IS 'Общината на имота. Точното местонахождение не се чете.';
COMMENT ON COLUMN deklaracii.item.area IS 'Площ в area_unit.';
COMMENT ON COLUMN deklaracii.item.area_unit IS 'кв.м или дка; NULL, когато формулярът назовава и двете.';
COMMENT ON COLUMN deklaracii.item.built_m2 IS 'Разгъната застроена площ, кв.м.';
COMMENT ON COLUMN deklaracii.item.year_acquired IS 'Година на придобиване.';
COMMENT ON COLUMN deklaracii.item.belongs_to IS 'declarant: декларатора; family: съпруг, партньор или дете (имената не се пазят).';
COMMENT ON COLUMN deklaracii.item.share IS 'Идеална част или дял, както са изписани.';
COMMENT ON COLUMN deklaracii.item.amount IS 'Сумата в currency, както е декларирана.';
COMMENT ON COLUMN deklaracii.item.currency IS 'Валута; NULL, когато не е посочена.';
COMMENT ON COLUMN deklaracii.item.equivalent IS 'Равностойността, посочена от декларатора.';
COMMENT ON COLUMN deklaracii.item.equivalent_currency IS 'Валутата на равностойността.';
COMMENT ON COLUMN deklaracii.item.family_amount IS 'Доход на съпруга/партньора за същия ред.';
COMMENT ON COLUMN deklaracii.item.basis IS 'Правно основание, от затворен списък.';
COMMENT ON COLUMN deklaracii.item.origin IS 'Произход на средствата, от затворен списък.';
COMMENT ON COLUMN deklaracii.item.interest_pct IS 'Лихвен процент, ако е записан в основанието на задължение.';
COMMENT ON COLUMN deklaracii.item.in_bg IS 'Сметка или вложение в страната.';
COMMENT ON COLUMN deklaracii.item.abroad IS 'Сметка или вложение в чужбина.';
COMMENT ON COLUMN deklaracii.item.company_name IS 'Дружеството, само когато е изписано с правна форма.';
COMMENT ON COLUMN deklaracii.item.declared_eik IS 'ЕИК, записан от декларатора, с проверена контролна цифра.';
COMMENT ON COLUMN deklaracii.item.company_eik IS 'Същият ЕИК, когато организацията е в core.org.';
COMMENT ON COLUMN deklaracii.item.role IS 'Участието в дружеството, от затворен списък.';
COMMENT ON COLUMN deklaracii.item.holdings IS 'Брой ценни книги.';
COMMENT ON COLUMN deklaracii.item.party IS 'Насрещна страна: bank, company, other или unnamed (без правна форма).';
COMMENT ON COLUMN deklaracii.item.party_name IS 'Юридическото лице насреща, когато е изписано с правна форма.';
COMMENT ON COLUMN deklaracii.item.by_declarant IS 'Обезпечение или разход от декларатора.';
COMMENT ON COLUMN deklaracii.item.for_declarant IS 'В полза на декларатора.';
COMMENT ON COLUMN deklaracii.item.by_family IS 'От съпруг, партньор или деца.';
COMMENT ON COLUMN deklaracii.item.for_family IS 'В полза на съпруг, партньор или деца.';
COMMENT ON COLUMN deklaracii.item.third_parties IS 'Редът назовава трето лице; имената не се четат.';
COMMENT ON COLUMN deklaracii.item.unreadable IS 'Колко стойности на реда не са разчетени като число.';

-- ---------------------------------------------------------------- the state of the source

CREATE VIEW deklaracii.source_state AS
SELECT DISTINCT ON (l.source) l.source, l.loaded_at AS last_read,
       (SELECT max(o.loaded_at) FROM ops.load o WHERE o.tool = l.tool AND o.source = l.source
          AND o.status IN ('loaded', 'confirmed', 'unchanged')) AS last_ok,
       CASE WHEN l.status IN ('loaded', 'confirmed', 'unchanged') THEN 'ok' WHEN l.status = 'held' THEN 'held' ELSE 'invalid' END AS status,
       l.reason AS error, l.rows
FROM ops.load l
WHERE l.tool = 'deklaracii'
ORDER BY l.source, l.loaded_at DESC, l.load_id DESC;
COMMENT ON VIEW deklaracii.source_state IS 'Последното четене на всеки източник.';
COMMENT ON COLUMN deklaracii.source_state.source IS 'list (списъците) или decl (декларациите).';
COMMENT ON COLUMN deklaracii.source_state.last_read IS 'Последно четене.';
COMMENT ON COLUMN deklaracii.source_state.last_ok IS 'Последно успешно четене.';
COMMENT ON COLUMN deklaracii.source_state.status IS 'ok, held или invalid.';
COMMENT ON COLUMN deklaracii.source_state.error IS 'Грешка или причина за задържане.';
COMMENT ON COLUMN deklaracii.source_state.rows IS 'Редове в последното четене.';

CREATE VIEW deklaracii.source_problem AS
SELECT source, ref, CASE status WHEN 'held' THEN 'held' ELSE 'invalid' END AS status, reason AS error, loaded_at AS last_read
FROM (SELECT DISTINCT ON (source, ref) source, ref, status, reason, loaded_at FROM ops.load WHERE tool = 'deklaracii'
      ORDER BY source, ref, loaded_at DESC, load_id DESC) last
WHERE status IN ('held', 'rejected');
COMMENT ON VIEW deklaracii.source_problem IS 'Ресурсите, чийто последен прочит е задържан или отхвърлен.';
COMMENT ON COLUMN deklaracii.source_problem.source IS 'list или decl.';
COMMENT ON COLUMN deklaracii.source_problem.ref IS 'Годината или годината и файла.';
COMMENT ON COLUMN deklaracii.source_problem.status IS 'held или invalid.';
COMMENT ON COLUMN deklaracii.source_problem.error IS 'Причина.';
COMMENT ON COLUMN deklaracii.source_problem.last_read IS 'Кога.';
