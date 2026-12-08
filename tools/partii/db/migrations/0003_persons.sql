ALTER TABLE partii_src.donation ADD COLUMN private_name core.person_name;
COMMENT ON COLUMN partii_src.donation.private_name IS 'Име на физически дарител от конкретния източников ред.';
ALTER TABLE partii_src.candidate_fund ADD COLUMN candidate_name core.person_name,
  ADD CONSTRAINT candidate_role_ck CHECK (candidate_name IS NULL OR role IS NOT DISTINCT FROM 'Кандидат');
COMMENT ON COLUMN partii_src.candidate_fund.candidate_name IS 'Име само при изрично посочена роля кандидат.';
ALTER TABLE partii_src.answer ADD COLUMN names_checked boolean NOT NULL DEFAULT false;
COMMENT ON COLUMN partii_src.answer.names_checked IS 'Имената са сверени с точния архивен отговор.';

ALTER TABLE pub_partii.donation ADD COLUMN masked pub.masked_name,
  ADD COLUMN source_rows integer NOT NULL DEFAULT 1,
  ADD CONSTRAINT donation_summary_ck CHECK (
    (donor_kind = 'summary' AND source_rows > 0 AND donation_day IS NULL AND masked IS NULL
     AND donor_name IS NULL AND decl = 'summary' AND row_no < 0)
    OR (donor_kind <> 'summary' AND source_rows = 1 AND row_no > 0));
COMMENT ON COLUMN pub_partii.donation.masked IS 'Маска за физически дарител при достигане на прага на избора.';
COMMENT ON COLUMN pub_partii.donation.source_rows IS 'Брой дарения в реда. Под прага се показва само сбор по получател.';
ALTER TABLE pub_partii.candidate_fund ADD COLUMN candidate_name pub.role_name,
  ADD CONSTRAINT candidate_role_ck CHECK (candidate_name IS NULL OR role IS NOT DISTINCT FROM 'Кандидат');
COMMENT ON COLUMN pub_partii.candidate_fund.candidate_name IS 'Име от ЕРИК само в изрична роля кандидат.';

ALTER TABLE pub_partii.donation DROP CONSTRAINT donation_no_person_ck,
  ADD CONSTRAINT donation_business_ck CHECK (donor_name IS NULL OR donor_kind IN ('legal','sole_trader'));
COMMENT ON COLUMN pub_partii.donation.donor_name IS 'Пълно наименование само за юридическо лице или изрично обозначен ЕТ.';
