"""The common per-municipality data contract (README, „Договорът“): every indicator the pages can show, and the one
query that reads it from the serving layer of the tool it comes from.

A query yields the columns COLUMNS, one row for each municipality and period. Rules of every query:
  * it reads pub_<slug> and pub.* only, never a clean or a landing table;
  * a missing value is a missing row, never 0;
  * `bucket` is the key of the period that does not move between reads (a year, a quarter end, a date, an election,
    a record). A snapshot of today has the empty bucket. A key that would change every day would look like lost rows;
  * `url` is a path inside the source tool, or the full address of a document.

`dataset` is the licence under which the numbers come. A dataset without the right to be shown is not read."""

COLUMNS = ('municipality_code', 'bucket', 'sub', 'period_start', 'period_end', 'value', 'weight', 'label', 'url', 'note')

# the tools the blocks link to: slug, name, the public address (overridden by <SLUG>_URL)
TOOLS = {
    'naselenie': 'Население', 'byudzhet': 'Бюджет', 'tender': 'Обществени поръчки', 'subsidii': 'Субсидии и помощи',
    'evrofondove': 'Еврофондове', 'obrazovanie': 'Образование', 'trud': 'Труд и пенсии',
    'sigurnost': 'Престъпност и пожари', 'izbori': 'Избори', 'imoti': 'Имоти', 'pazar': 'Пазар',
    'administracia': 'Администрация и ЗДОИ', 'zakoni': 'Закони и решения', 'kontrol': 'Одити и контрол',
}

# the blocks of a municipality page, in their order: key, title, tool
BLOCKS = [
    ('naselenie', 'Население', 'naselenie'), ('byudzhet', 'Дълг и задължения', 'byudzhet'),
    ('tender', 'Обществени поръчки', 'tender'), ('subsidii', 'Земеделски субсидии', 'subsidii'),
    ('evrofondove', 'Европроекти', 'evrofondove'), ('obrazovanie', 'Образование', 'obrazovanie'),
    ('izbori', 'Избори за Народно събрание', 'izbori'), ('imoti', 'Имотни сделки', 'imoti'),
    ('administracia', 'Общинска администрация', 'administracia'), ('zakoni', 'Обществени консултации', 'zakoni'),
    ('kontrol', 'Одити и проверки', 'kontrol'), ('pazar', 'Магазини', 'pazar'),
    ('trud', 'Безработица в областта', 'trud'), ('sigurnost', 'Престъпност в областта', 'sigurnost'),
]


def _i(code, block, dataset, title, unit, definition, sql, *, digits=0, compare=None, per_person=False,
       scope='municipality', items=False, example=None):
    return dict(code=code, block=block, dataset=dataset, title=title, unit=unit, definition=definition, sql=sql,
                digits=digits, compare=compare, per_person=per_person, scope=scope, items=items, example=example)


# ---------------------------------------------------------------- Население

_POP = '''WITH s AS (SELECT DISTINCT ON (as_of, municipality_code) as_of, municipality_code, {column} AS v
    FROM pub_naselenie.population ORDER BY as_of, municipality_code, (table_kind = 'monthly') DESC)
SELECT s.municipality_code, s.as_of::text, '', s.as_of, s.as_of, s.v, NULL::numeric, NULL,
       '/obshtini/' || m.eik, NULL
FROM s JOIN pub.municipality m USING (municipality_code)'''

# ---------------------------------------------------------------- Бюджет (МФ)

_DEBT = '''SELECT v.municipality_code, v.as_of::text, '', v.as_of, v.as_of,
       CASE v.currency WHEN 'EUR' THEN v.amount WHEN 'BGN' THEN round(v.amount / 1.95583, 2) END, NULL::numeric, NULL,
       '/obshtini/' || m.eik, CASE v.currency WHEN 'BGN' THEN 'превърнато от левове по 1,95583' END
FROM pub_byudzhet.municipal_value v JOIN pub.municipality m USING (municipality_code)
WHERE v.measure = '{measure}' AND v.amount IS NOT NULL AND v.currency IN ('EUR', 'BGN')'''

# ---------------------------------------------------------------- Тендер
# The municipality and its units are the buyers whose EIK starts with the EIK of the municipality.

_TENDER = '''WITH c AS (
  SELECT m.municipality_code, m.eik, extract(year FROM c.effective_date)::int AS y, c.amount_eur, c.is_framework,
         c.offers_count
  FROM pub_tender.contract c JOIN pub.municipality m ON m.eik = left(c.buyer_eik, 9)
  WHERE c.effective_date IS NOT NULL AND c.effective_date BETWEEN date '2007-01-01' AND current_date),
cover AS (SELECT max(effective_date) AS d FROM pub_tender.contract WHERE effective_date <= current_date)
SELECT c.municipality_code, c.y::text, '', make_date(c.y, 1, 1), least(make_date(c.y, 12, 31), max(cover.d)),
       {value}, {weight}, NULL, '/buyers/' || min(c.eik), {note}
FROM c, cover GROUP BY c.municipality_code, c.y {having}'''

# ---------------------------------------------------------------- Субсидии (ДФЗ): the newest good read of each year

_SUBSIDII = '''WITH s AS (SELECT fy, max(snap_day) AS snap_day FROM pub_subsidii.build WHERE ok GROUP BY fy)
SELECT f.municipality_code, f.fy::text, '', y.starts, y.ends, {value}, NULL::numeric, NULL, '/obshtini/' || m.eik,
       'прочит на ДФЗ към ' || to_char(s.snap_day, 'DD.MM.YYYY')
FROM pub_subsidii.municipality_fy f JOIN s USING (fy, snap_day) JOIN pub_subsidii.fiscal_year y USING (fy)
JOIN pub.municipality m USING (municipality_code)
GROUP BY f.municipality_code, f.fy, y.starts, y.ends, y.eur_per_unit, m.eik, s.snap_day {having}'''

# ---------------------------------------------------------------- Еврофондове (ИСУН)

_EVRO = '''WITH read AS (SELECT max(last_ok)::date AS d FROM pub_evrofondove.source_state),
place AS (SELECT programme_id, project_id, count(*) AS places, min(municipality_code) AS municipality_code
          FROM pub_evrofondove.project_place GROUP BY 1, 2)
{select}'''

_EVRO_COUNT = _EVRO.format(select='''SELECT p.municipality_code, '', '', NULL::date, read.d,
       count(DISTINCT (p.programme_id, p.project_id))::numeric, NULL::numeric, NULL,
       '/proekti?oblast=' || m.oblast_code || '&obshtina=' || p.municipality_code, NULL
FROM pub_evrofondove.project_place p JOIN pub.municipality m USING (municipality_code), read
WHERE read.d IS NOT NULL GROUP BY p.municipality_code, m.oblast_code, read.d''')

_EVRO_SUM = _EVRO.format(select='''SELECT m.municipality_code, '', '', NULL::date, read.d, sum(p.{column}), NULL::numeric, NULL,
       '/proekti?oblast=' || m.oblast_code || '&obshtina=' || m.municipality_code,
       'само проектите с едно място в тази община: ' || count(*) || ' бр.'
FROM place x JOIN pub_evrofondove.project p USING (programme_id, project_id)
JOIN pub.municipality m ON m.municipality_code = x.municipality_code, read
WHERE x.places = 1 AND read.d IS NOT NULL
GROUP BY m.municipality_code, m.oblast_code, read.d HAVING sum(p.{column}) IS NOT NULL''')

# ---------------------------------------------------------------- Образование (МОН)
# НВО VII from 2018/2019: in 2017/2018 the scale was different (0-65 points).

_NVO7 = '''SELECT s.municipality_code, s.school_year, '', make_date(left(s.school_year, 4)::int, 9, 15),
       make_date(right(s.school_year, 4)::int, 6, 30), round(sum(e.score * e.takers) / sum(e.takers), 2),
       sum(e.takers)::numeric, NULL, '/karta?exam=nvo7&year=' || replace(s.school_year, '/', '%2F'),
       'училища: ' || count(*) || ', явили се: ' || sum(e.takers)
FROM pub_obrazovanie.school s JOIN pub_obrazovanie.exam_result e USING (school_year, neispuo)
WHERE e.subject = '{subject}' AND s.municipality_code IS NOT NULL AND e.takers > 0 AND e.score IS NOT NULL
  AND left(s.school_year, 4)::int >= 2018
GROUP BY s.municipality_code, s.school_year'''

_DZI = '''WITH p AS (SELECT DISTINCT ON (school_year) resource, school_year FROM pub_obrazovanie.dzi_publication
    WHERE session = 'may' AND kind = 'mandatory' ORDER BY school_year, updated_on DESC, resource)
SELECT r.municipality_code, p.school_year, '', make_date(left(p.school_year, 4)::int, 9, 15),
       make_date(right(p.school_year, 4)::int, 6, 30), round(sum(r.score * r.takers) / sum(r.takers), 2),
       sum(r.takers)::numeric, NULL, '/matura', 'явили се: ' || sum(r.takers)
FROM pub_obrazovanie.dzi_result r JOIN p USING (resource)
WHERE r.is_school AND r.subject LIKE 'БЕЛ%' AND r.municipality_code IS NOT NULL AND r.takers > 0 AND r.score IS NOT NULL
GROUP BY r.municipality_code, p.school_year'''

# ---------------------------------------------------------------- Избори (ЦИК), parliamentary

_TURNOUT = '''SELECT t.place_code, t.election_code, '', e.held_on, e.held_on,
       round(100.0 * t.voted / (t.voters_list + coalesce(t.added, 0)), 2), (t.voters_list + coalesce(t.added, 0))::numeric,
       NULL, '/rezultati?e=' || t.election_code || '&o=' || m.oblast_code || '&obsht=' || t.place_code, e.title_bg
FROM pub_izbori.turnout t JOIN pub_izbori.election e USING (election_code)
JOIN pub.municipality m ON m.municipality_code = t.place_code
WHERE t.level = 'municipality' AND e.kind = 'ns' AND t.voted IS NOT NULL AND t.voters_list > 0'''

_PARTIES = '''WITH r AS (SELECT r.election_code, r.place_code, r.party_id,
       round(100.0 * r.votes / nullif(t.valid_votes, 0), 2) AS share,
       row_number() OVER (PARTITION BY r.election_code, r.place_code ORDER BY r.votes DESC, r.party_id) AS n
  FROM pub_izbori.result r JOIN pub_izbori.turnout t USING (election_code, level, place_code)
  WHERE r.level = 'municipality')
SELECT r.place_code, r.election_code, lpad(r.party_id::text, 6, '0'), e.held_on, e.held_on, r.share, NULL::numeric,
       p.party_name, '/rezultati?e=' || r.election_code || '&o=' || m.oblast_code || '&obsht=' || r.place_code, e.title_bg
FROM r JOIN pub_izbori.election e USING (election_code) JOIN pub_izbori.party p USING (election_code, party_id)
JOIN pub.municipality m ON m.municipality_code = r.place_code
WHERE e.kind = 'ns' AND r.n <= 5 AND r.share IS NOT NULL'''

# ---------------------------------------------------------------- Имоти (Имотен регистър, ЧСИ)
# The act types of „покупко-продажби“, as Имоти groups them (its app/labels.py). A month that was read and has no act
# of a municipality is a real zero; a year with no month read has no row.

SALE_ACTS = ('10000800000000015553', '10001400000000016494', '10000800000000015554', '10001400000000016495')

_SALES = '''WITH months AS (SELECT extract(year FROM month)::int AS y, month FROM pub_imoti.month WHERE has_data),
years AS (SELECT y, count(*) AS n, max((month + interval '1 month' - interval '1 day')::date) AS last
          FROM months GROUP BY y),
acts AS (SELECT extract(year FROM month)::int AS y, municipality_code, sum(n) AS n FROM pub_imoti.place_count
         WHERE act_type_id IN ('{acts}') GROUP BY 1, 2)
SELECT m.municipality_code, years.y::text, '', make_date(years.y, 1, 1), years.last, coalesce(a.n, 0)::numeric,
       NULL::numeric, NULL, '/obshtini/' || m.municipality_code, 'месеци с данни: ' || years.n
FROM years CROSS JOIN pub.municipality m LEFT JOIN acts a ON a.y = years.y AND a.municipality_code = m.municipality_code
WHERE NOT m.is_gone'''.format(acts="', '".join(SALE_ACTS))

_FORCED = '''WITH read AS (SELECT max(published_at)::date AS d FROM pub_imoti.forced_sale)
SELECT m.municipality_code, '', '', NULL::date, read.d, count(f.id)::numeric, NULL::numeric, NULL,
       '/prinuditelni', NULL
FROM pub.municipality m CROSS JOIN read
LEFT JOIN pub_imoti.forced_sale f ON f.municipality_code = m.municipality_code AND f.gone_at IS NULL AND f.term_to >= read.d
WHERE NOT m.is_gone AND read.d IS NOT NULL GROUP BY m.municipality_code, read.d'''

# ---------------------------------------------------------------- Пазар (КЗП)

_PAZAR = '''WITH d AS (SELECT max(day) AS day FROM pub_pazar.municipality_day)
SELECT m.municipality_code, '', '', d.day, d.day, p.{column}::numeric, NULL::numeric, NULL, '/karta', NULL
FROM d JOIN pub_pazar.municipality_day p USING (day) JOIN pub.municipality m ON m.eik = p.municipality_id'''

# ---------------------------------------------------------------- Администрация (ИИСДА, pitay)

_STAFF = '''SELECT municipality_code, '', '', NULL::date, max(read_on), sum({column}), NULL::numeric, NULL,
       '/administracii?m=' || municipality_code, NULL
FROM pub_administracia.structure WHERE category = 'municipality_administrations' AND municipality_code IS NOT NULL
GROUP BY municipality_code HAVING sum({column}) IS NOT NULL'''

_FOI = '''WITH read AS (SELECT max(last_ok)::date AS d FROM pub_administracia.source_state)
SELECT i.municipality_code, '', '', NULL::date, read.d, sum(i.{column})::numeric, NULL::numeric, NULL, '/zdoi', NULL
FROM pub_administracia.institution i, read
WHERE i.municipality_code IS NOT NULL AND read.d IS NOT NULL GROUP BY i.municipality_code, read.d
HAVING sum(i.{column}) IS NOT NULL'''

# ---------------------------------------------------------------- Закони (strategy.bg)

_CONSULT = '''SELECT m.municipality_code, extract(year FROM c.opened)::int::text, '',
       make_date(extract(year FROM c.opened)::int, 1, 1), max(c.opened), count(*)::numeric, NULL::numeric, NULL,
       '/konsultacii?municipality=' || m.eik, NULL
FROM pub_zakoni.consultation c JOIN pub.municipality m ON m.eik = c.municipality_id
GROUP BY m.municipality_code, m.eik, extract(year FROM c.opened)::int'''

# ---------------------------------------------------------------- Контрол (Сметна палата, АДФИ), matched by EIK only

_AUDITS = '''SELECT m.municipality_code, a.record_id, '', NULL::date, make_date(a.publication_year::int, 12, 31), NULL::numeric,
       NULL::numeric, a.title, '/oditi/' || a.record_id, a.publication_year
FROM pub_kontrol.audit_report a JOIN pub.municipality m ON m.eik = a.eik
WHERE a.publication_year ~ '^[0-9]{4}$\''''

_INSPECTIONS = '''SELECT m.municipality_code, i.record_id, '', NULL::date, make_date(y.year, 12, 31), i.violations_count::numeric,
       NULL::numeric, i.title, '/inspekcii', i.report_period
FROM pub_kontrol.inspection i JOIN pub.municipality m ON m.eik = i.eik
CROSS JOIN LATERAL (SELECT max(x[1]::int) AS year FROM regexp_matches(i.report_period, '(20[0-9][0-9])', 'g') AS x) y
WHERE y.year IS NOT NULL'''

# ---------------------------------------------------------------- Труд (Агенция по заетостта), by oblast

_UNEMPLOYMENT = '''SELECT m.municipality_code, u.month::text, '', u.month,
       (u.month + interval '1 month' - interval '1 day')::date, u.rate, NULL::numeric, NULL,
       '/oblasti/' || u.oblast_code, NULL
FROM pub_trud.unemployment u JOIN pub.municipality m ON m.oblast_code = u.oblast_code
WHERE u.oblast_code IS NOT NULL AND NOT m.is_gone'''

# ---------------------------------------------------------------- Сигурност (МВР), by oblast directorate

_CRIME = '''SELECT m.municipality_code, o.year::text, '', make_date(o.year, 1, 1), make_date(o.year, 12, 31), o.value,
       NULL::numeric, NULL, '/oblasti/' || s.code, NULL
FROM pub_sigurnost.observation o JOIN pub_sigurnost.structure s ON s.code = o.structure_code
JOIN pub.oblast ob ON ob.nuts3_code = s.nuts_code
JOIN pub.municipality m ON m.oblast_code = ob.oblast_code
WHERE o.family = 'structures' AND o.indicator = 'per100k' AND s.kind = 'oblast' AND o.value IS NOT NULL
  AND o.row_no = (SELECT min(x.row_no) FROM pub_sigurnost.observation x
                  WHERE (x.year, x.family, x.structure_code, x.indicator) = (o.year, o.family, o.structure_code, o.indicator))
  AND NOT m.is_gone'''

INDICATORS = [
    _i('pop_current', 'naselenie', 'naselenie.grao', 'Жители по настоящ адрес', 'души',
       'Лицата с настоящ адрес в общината по таблиците на ГРАО към датата. Това е адресна регистрация, не преброяване.',
       _POP.format(column='current'), compare='sum'),
    _i('pop_permanent', 'naselenie', 'naselenie.grao', 'Жители по постоянен адрес', 'души',
       'Лицата с постоянен адрес в общината по таблиците на ГРАО към датата.',
       _POP.format(column='permanent'), compare='sum'),
    _i('debt', 'byudzhet', 'byudzhet.mf', 'Общински дълг', '€',
       'Дългът на общината към датата по данните на Министерството на финансите.',
       _DEBT.format(measure='debt'), compare='sum', per_person=True),
    _i('overdue', 'byudzhet', 'byudzhet.mf', 'Просрочени задължения', '€',
       'Задължения, чийто срок за плащане е минал, към датата по МФ.', _DEBT.format(measure='overdue'),
       compare='sum', per_person=True),
    _i('liabilities', 'byudzhet', 'byudzhet.mf', 'Задължения за разходи', '€',
       'Задължения за разходи към края на тримесечието по МФ.', _DEBT.format(measure='liabilities'),
       compare='sum', per_person=True),
    _i('commitments', 'byudzhet', 'byudzhet.mf', 'Поети ангажименти за разходи', '€',
       'Ангажименти за разходи, поети, но още неплатени, към края на тримесечието по МФ.',
       _DEBT.format(measure='commitments'), compare='sum', per_person=True),
    _i('tender_contracts', 'tender', 'tender.eop', 'Договори по обществени поръчки', 'договора',
       'Договорите, сключени през годината от общината и звената ѝ със същия ЕИК като възложител. Районните '
       'администрации със собствен ЕИК и дружествата на общината не се броят тук.',
       _TENDER.format(value='count(*)::numeric', weight='NULL::numeric', note='NULL', having=''), compare='sum'),
    _i('tender_amount', 'tender', 'tender.eop', 'Стойност на договорите', '€',
       'Сбор на стойностите в евро на договорите през годината, без рамковите споразумения. Договорите без стойност '
       'не влизат в сбора; броят им е до числото.',
       _TENDER.format(value='sum(c.amount_eur) FILTER (WHERE NOT c.is_framework)', weight='NULL::numeric',
                      note="'без стойност: ' || count(*) FILTER (WHERE c.amount_eur IS NULL)",
                      having='HAVING sum(c.amount_eur) FILTER (WHERE NOT c.is_framework) IS NOT NULL'),
       compare='sum', per_person=True),
    _i('tender_single_bid', 'tender', 'tender.eop', 'Договори с една оферта', '%',
       'Дял на договорите с точно една оферта от договорите с известен брой оферти. Една оферта не е нарушение.',
       _TENDER.format(value='round(100.0 * count(*) FILTER (WHERE c.offers_count = 1) / count(c.offers_count), 1)',
                      weight='count(c.offers_count)::numeric', note="'с известен брой оферти: ' || count(c.offers_count)",
                      having='HAVING count(c.offers_count) > 0'), digits=1, compare='weighted',
       example='40% значи, че при 4 от 10 договора с известен брой оферти е постъпила само една.'),
    _i('subsidii_amount', 'subsidii', 'subsidii.paid', 'Платени земеделски субсидии', '€',
       'Изплатеното по списъка на ДФЗ за финансовата година (16 октомври до 15 октомври) на получатели с тази община.',
       _SUBSIDII.format(value='round(sum(f.total) * y.eur_per_unit, 2)',
                        having='HAVING sum(f.total) IS NOT NULL AND y.eur_per_unit IS NOT NULL'),
       compare='sum', per_person=True),
    _i('subsidii_recipients', 'subsidii', 'subsidii.paid', 'Получатели на субсидии', 'получатели',
       'Редовете „ОБЩО“ в списъка на ДФЗ за годината, по един на получател с тази община.',
       _SUBSIDII.format(value='sum(f.recipients)::numeric', having=''), compare='sum'),
    _i('evro_projects', 'evrofondove', 'evrofondove.isun', 'Проекти с европейски средства', 'проекта',
       'Проектите в ИСУН, в чиито места на изпълнение е общината, от всички програмни периоди в ИСУН.',
       _EVRO_COUNT, compare=None),
    _i('evro_total', 'evrofondove', 'evrofondove.isun', 'Договорени средства по проектите само в общината', '€',
       'Общата стойност на проектите, чието единствено място на изпълнение е тази община. Проектите с няколко места '
       'не се разпределят и не влизат тук.', _EVRO_SUM.format(column='total_eur'), compare='sum', per_person=True),
    _i('evro_paid', 'evrofondove', 'evrofondove.isun', 'Реално платени по тях', '€',
       'Платеното по същите проекти.', _EVRO_SUM.format(column='paid_eur'), compare='sum', per_person=True),
    _i('nvo7_bel', 'obrazovanie', 'obrazovanie.nvo7', 'НВО след VII клас: български език', 'точки',
       'Средни точки на явилите се от училищата в общината, претеглени по броя им. Скалата е до 100.',
       _NVO7.format(subject='БЕЛ'), digits=2, compare='weighted'),
    _i('nvo7_mat', 'obrazovanie', 'obrazovanie.nvo7', 'НВО след VII клас: математика', 'точки',
       'Средни точки на явилите се от училищата в общината, претеглени по броя им. Скалата е до 100.',
       _NVO7.format(subject='МАТ'), digits=2, compare='weighted'),
    _i('dzi_bel', 'obrazovanie', 'obrazovanie.dzi', 'Матура по български език', 'оценка',
       'Среден успех на майската задължителна матура по БЕЛ в училищата от общината (скала 2 до 6).', _DZI,
       digits=2, compare='weighted'),
    _i('turnout', 'izbori', 'izbori.results', 'Избирателна активност', '%',
       'Гласували спрямо избирателите в списъците и дописаните в деня.', _TURNOUT, digits=1, compare='weighted'),
    _i('parties', 'izbori', 'izbori.results', 'Най-много гласове', '%',
       'Дял от действителните гласове на петте списъка с най-много гласове в общината.', _PARTIES, digits=1,
       items=True),
    _i('sales', 'imoti', 'imoti.register', 'Покупко-продажби', 'акта',
       'Вписани актове за покупко-продажба в Имотния регистър за годината. Акт с имоти в две общини се брои във всяка.',
       _SALES, compare='sum'),
    _i('forced_sales', 'imoti', 'imoti.sales', 'Обявени принудителни продажби', 'обяви',
       'Обявите на частните съдебни изпълнители с още отворен срок.', _FORCED, compare='sum'),
    _i('staff', 'administracia', 'administracia.register', 'Щатна численост на администрацията', 'щатни бройки',
       'Щатът на общинската администрация по ИИСДА.', _STAFF.format(column='staff_total'), digits=1,
       compare='sum'),
    _i('vacant', 'administracia', 'administracia.register', 'Незаети щатни бройки', 'щатни бройки',
       'Незаетите щатни бройки по ИИСДА.', _STAFF.format(column='vacant_total'), digits=1, compare='sum'),
    _i('foi_total', 'administracia', 'administracia.foi', 'Заявления за достъп до информация', 'заявления',
       'Заявленията към общината, видими в платформата на МС. Подадените по друг път не са в нея.',
       _FOI.format(column='total'), compare='sum'),
    _i('foi_refused', 'administracia', 'administracia.foi', 'От тях неодобрени', 'заявления',
       'Заявленията, отбелязани в платформата като неодобрени.', _FOI.format(column='refused'), compare='sum'),
    _i('consultations', 'zakoni', 'zakoni.amc', 'Открити обществени консултации', 'консултации',
       'Консултациите на общината в Портала за обществени консултации, по година на откриване.', _CONSULT,
       compare='sum'),
    _i('audits', 'kontrol', 'kontrol.nao', 'Одитни доклади на Сметната палата', 'доклада',
       'Доклади, чийто одитиран обект е общината по ЕИК. Доклад без ЕИК не е включен.', _AUDITS, items=True),
    _i('inspections', 'kontrol', 'kontrol.adfi', 'Финансови инспекции на АДФИ', 'инспекции',
       'Приключили инспекции с одитиран обект общината по ЕИК.', _INSPECTIONS, items=True),
    _i('stores', 'pazar', 'pazar.kolkostruva', 'Магазини с подадени цени', 'магазина',
       'Обектите на вериги в общината, подали цени в „Колко струва“ на последния ден. Не са всички магазини.',
       _PAZAR.format(column='n_stores'), compare='sum'),
    _i('chains', 'pazar', 'pazar.kolkostruva', 'Вериги с обекти', 'вериги',
       'Веригите с поне един такъв обект в общината.', _PAZAR.format(column='n_chains')),
    _i('unemployment', 'trud', 'trud.az', 'Регистрирана безработица в областта', '%',
       'Равнище на регистрираните безработни в цялата област по Агенцията по заетостта, не в общината.',
       _UNEMPLOYMENT, digits=2, scope='oblast'),
    _i('crime', 'sigurnost', 'sigurnost.police', 'Престъпления на 100 000 души в областта', 'на 100 000',
       'Регистрираните престъпления на 100 000 души в областната дирекция на МВР, по таблицата на МВР. Стойността е '
       'за областта, не за общината.', _CRIME, digits=1, scope='oblast'),
]

BY_CODE = {i['code']: i for i in INDICATORS}
assert len(BY_CODE) == len(INDICATORS), 'two indicators with one code'
