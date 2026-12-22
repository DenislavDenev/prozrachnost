-- The serving layer of Декларации: the finished tables its pages read, and nothing else do they read.
-- It is filled only by a publication (db/publish/*.sql through pipeline.publish()). No key of a person.
DO $$ BEGIN IF to_regnamespace('pub_deklaracii') IS NULL THEN CREATE SCHEMA pub_deklaracii; END IF; END $$;
COMMENT ON SCHEMA pub_deklaracii IS 'Декларации, слой за показване.';

CREATE TABLE pub_deklaracii.entry (
  year        integer NOT NULL,
  entry_id    bigint NOT NULL,
  category    text NOT NULL,
  institution text NOT NULL,
  declarant   pub.role_name NOT NULL,
  position    text NOT NULL,
  xml_file    text,
  listed      boolean NOT NULL,
  read        boolean NOT NULL,
  failed      boolean NOT NULL,
  CONSTRAINT entry_pk PRIMARY KEY (year, entry_id)
);
CREATE INDEX entry_category_idx ON pub_deklaracii.entry (year, category);
CREATE INDEX entry_file_idx ON pub_deklaracii.entry (year, xml_file);

CREATE TABLE pub_deklaracii.declaration (
  year         integer NOT NULL,
  xml_file     text NOT NULL,
  form         text NOT NULL,
  declarant    pub.role_name NOT NULL,
  work         text,
  position     text,
  entry_number text,
  entry_date   date,
  decl_type    text,
  decl_year    integer,
  decl_date    date,
  reversal     boolean NOT NULL,
  read_at      timestamptz NOT NULL,
  CONSTRAINT declaration_pk PRIMARY KEY (year, xml_file)
);

CREATE TABLE pub_deklaracii.tbl (
  year        integer NOT NULL,
  xml_file    text NOT NULL,
  table_num   text NOT NULL,
  section     text NOT NULL,
  description text NOT NULL,
  declared    boolean NOT NULL,
  disabled    boolean NOT NULL,
  CONSTRAINT tbl_pk PRIMARY KEY (year, xml_file, table_num),
  CONSTRAINT tbl_declaration_fk FOREIGN KEY (year, xml_file) REFERENCES pub_deklaracii.declaration (year, xml_file) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE pub_deklaracii.item (
  year                integer NOT NULL,
  xml_file            text NOT NULL,
  table_num           text NOT NULL,
  row_no              integer NOT NULL,
  section             text NOT NULL,
  group_label         text,
  kind                text,
  make                text,
  municipality        text,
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
  CONSTRAINT item_pk PRIMARY KEY (year, xml_file, table_num, row_no),
  CONSTRAINT item_tbl_fk FOREIGN KEY (year, xml_file, table_num) REFERENCES pub_deklaracii.tbl (year, xml_file, table_num) DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX item_company_idx ON pub_deklaracii.item (year, company_name) WHERE company_name IS NOT NULL;

CREATE TABLE pub_deklaracii.year_stat (
  year         integer NOT NULL,
  persons      integer NOT NULL,
  declarations integer NOT NULL,
  files        integer NOT NULL,
  files_read   integer NOT NULL,
  files_failed integer NOT NULL,
  no_file      integer NOT NULL,
  institutions integer NOT NULL,
  categories   integer NOT NULL,
  list_read_at timestamptz NOT NULL,
  CONSTRAINT year_stat_pk PRIMARY KEY (year)
);

CREATE TABLE pub_deklaracii.category_stat (
  year         integer NOT NULL,
  category     text NOT NULL,
  declarations integer NOT NULL,
  files        integer NOT NULL,
  files_read   integer NOT NULL,
  with_property integer NOT NULL,
  with_vehicle  integer NOT NULL,
  with_debt     integer NOT NULL,
  with_company  integer NOT NULL,
  CONSTRAINT category_stat_pk PRIMARY KEY (year, category)
);

CREATE TABLE pub_deklaracii.source_state (
  source    text NOT NULL,
  last_read timestamptz NOT NULL,
  last_ok   timestamptz,
  status    text NOT NULL,
  error     text,
  rows      integer,
  CONSTRAINT source_state_pk PRIMARY KEY (source)
);

CREATE TABLE pub_deklaracii.source_problem (
  source    text NOT NULL,
  ref       text NOT NULL,
  status    text NOT NULL,
  error     text,
  last_read timestamptz NOT NULL,
  CONSTRAINT source_problem_pk PRIMARY KEY (source, ref)
);
