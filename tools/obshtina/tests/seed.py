"""Made-up rows in the real serving tables of the other tools, for two or three municipalities. Every expected number in
the tests comes from here."""

VARNA, BURGAS, BYALA_VARNA, BYALA_RUSE = 'VAR06', 'BGS04', 'VAR05', 'RSE04'


def eik(c, code):
    return c.execute('SELECT eik FROM pub.municipality WHERE municipality_code = %s', (code,)).fetchone()[0]


def run(c, sql, *rows):
    with c.cursor() as cur:
        for row in rows:
            cur.execute(sql, row)


def naselenie(c, dates=(('2024-12-15', 300000, 200000), ('2025-12-15', 310000, 190000))):
    for day, varna, burgas in dates:
        run(c, "INSERT INTO pub_naselenie.snapshot VALUES (%s, 'monthly', 'https://www.grao.bg/tables.html')", (day,))
        run(c, "INSERT INTO pub_naselenie.population VALUES (%s, 'monthly', %s, %s, %s, 0)",
            (day, VARNA, varna + 1000, varna), (day, BURGAS, burgas + 1000, burgas))


def byudzhet(c):
    for kind, day, currency in (('debt', '2025-12-31', 'BGN'), ('indicators', '2025-12-31', 'BGN'),
                                ('debt', '2026-03-31', 'EUR')):
        run(c, "INSERT INTO pub_byudzhet.report VALUES (%s, %s, 'u', '1', %s, 'ok')", (kind, day, currency))
    sql = "INSERT INTO pub_byudzhet.municipal_value VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
    run(c, sql,
        ('2025-12-31', 'debt', VARNA, 'debt', 195583, 'BGN', 'BGN', 195583),
        ('2026-03-31', 'debt', VARNA, 'debt', 250000, 'EUR', 'EUR', 250000),
        ('2025-12-31', 'debt', BURGAS, 'debt', None, 'BGN', 'BGN', None),
        ('2025-12-31', 'indicators', VARNA, 'overdue', 0, 'BGN', 'BGN', 0),
        ('2025-12-31', 'indicators', VARNA, 'liabilities', 100, 'BGN', 'BGN', 100),
        ('2025-12-31', 'indicators', VARNA, 'commitments', 200, 'BGN', 'BGN', 200))


def tender(c):
    sql = """INSERT INTO pub_tender.contract (id, source, source_day, buyer_eik, effective_date, amount_eur, offers_count,
        is_framework, value_flag, date_flag, annex_count) VALUES (%s, 'test', '2026-01-01', %s, %s, %s, %s, %s, 'ok', 'ok', 0)"""
    varna = eik(c, VARNA)
    run(c, sql,
        ('a', varna, '2025-02-01', 1000, 1, False),
        ('b', varna + '0011', '2025-03-01', 500, 3, False),          # a unit of the municipality: the same EIK plus four
        ('c', varna, '2025-04-01', None, None, False),               # no value and unknown offers
        ('d', varna, '2025-05-01', 9999, 5, True),                   # a framework is counted, its amount is not summed
        ('e', '999999999', '2025-05-01', 7000, 1, False),            # not a municipality
        ('f', eik(c, BURGAS), '2025-06-01', 100, 1, False))


def subsidii(c):
    run(c, """INSERT INTO pub_subsidii.fiscal_year (fy, starts, ends, label_bg, currency, eur_per_unit, in_form, names_until,
        name_threshold_eur) VALUES (2025, '2024-10-16', '2025-10-15', 'ФГ 2025', 'BGN', 0.5, true, '2027-05-31', 1250)""", ())
    for day, ok in (('2025-11-01', True), ('2025-12-01', True), ('2025-12-15', False)):
        run(c, "INSERT INTO pub_subsidii.build (fy, snap_day, ok) VALUES (2025, %s, %s)", (day, ok))
    sql = """INSERT INTO pub_subsidii.municipality_fy (fy, snap_day, municipality_code, kind, recipients, total)
             VALUES (2025, %s, %s, %s, %s, %s)"""
    run(c, sql, ('2025-11-01', VARNA, 'legal', 1, 100), ('2025-12-01', VARNA, 'legal', 2, 1000),
        ('2025-12-01', VARNA, 'natural', 3, 200), ('2025-12-15', VARNA, 'legal', 9, 999999))


def evrofondove(c):
    run(c, "INSERT INTO pub_evrofondove.source_state VALUES ('isun', now(), '2026-12-01', 'ok', NULL, 1)", ())
    run(c, """INSERT INTO pub_evrofondove.programme VALUES (1, 'П', '2021-2027', 2, 0, 0, 0, NULL, NULL, NULL, 0, 0, 0,
              now())""", ())
    run(c, """INSERT INTO pub_evrofondove.project (programme_id, project_id, total_eur, paid_eur, kind, places)
              VALUES (1, %s, %s, %s, 'legal', '')""", ('one', 300, 100), ('two', 5000, 4000))
    obl = c.execute("SELECT oblast_code FROM pub.municipality WHERE municipality_code = %s", (VARNA,)).fetchone()[0]
    sql = "INSERT INTO pub_evrofondove.project_place VALUES (1, %s, %s, %s, %s)"
    run(c, sql, ('one', 1, obl, VARNA), ('two', 1, obl, VARNA), ('two', 2, obl, BYALA_VARNA))


def obrazovanie(c):
    for year in ('2017/2018', '2024/2025'):
        run(c, """INSERT INTO pub_obrazovanie.nvo7_publication VALUES (%s, 'r', 'r', '2025-07-01', '2025-07-01', 2, 2, '{}',
                  'ok')""", (year,))
        run(c, """INSERT INTO pub_obrazovanie.school VALUES (%s, %s, 'Училище', 'Варна', 'Варна', 'Варна', true, %s, NULL)""",
            (year, 's1', VARNA), (year, 's2', VARNA))
        run(c, "INSERT INTO pub_obrazovanie.exam_result VALUES (%s, %s, 'БЕЛ', %s, %s, 'точки')",
            (year, 's1', 10, 40), (year, 's2', 30, 80))
        run(c, "INSERT INTO pub_obrazovanie.exam_result VALUES (%s, %s, 'МАТ', %s, %s, 'точки')", (year, 's1', 10, 40))
    run(c, """INSERT INTO pub_obrazovanie.dzi_publication VALUES ('d', '2024/2025', 'may', 'mandatory', '2025-07-01', NULL,
              'ok', 2, 1, 0, 1, 1, '{}', 0, 0, 0)""", ())
    run(c, """INSERT INTO pub_obrazovanie.dzi_result VALUES ('d', 1, 'БЕЛ', 's1', 'У', 'Варна', 'Варна', 'Варна', 20, 4.5,
              true, true, %s, NULL)""", (VARNA,))


def izbori(c):
    for code, kind, day in (('ns24', 'ns', '2024-10-27'), ('mi23', 'mi', '2023-10-29')):
        run(c, """INSERT INTO pub_izbori.election (election_code, kind, held_on, round, title_bg, results_url, is_imported)
                  VALUES (%s, %s, %s, 1, %s, 'https://results.cik.bg/', true)""", (code, kind, day, 'Избори ' + code))
        run(c, """INSERT INTO pub_izbori.turnout VALUES (%s, 'municipality', %s, 10, 900, 100, 400, 0, 0, 380)""",
            (code, VARNA))
        for n in range(1, 8):
            run(c, "INSERT INTO pub_izbori.party VALUES (%s, %s, %s, %s, 0)", (code, n, f'Партия {n}', n))
            run(c, "INSERT INTO pub_izbori.result VALUES (%s, 'municipality', %s, %s, %s, 0, 0)",
                (code, VARNA, n, (8 - n) * 10))


def imoti(c):
    run(c, "INSERT INTO pub_imoti.month (month, resource_uri, has_data) VALUES ('2025-01-01', 'r', true)", ())
    run(c, "INSERT INTO pub_imoti.month (month, resource_uri, has_data) VALUES ('2025-02-01', 'r', false)", ())
    run(c, "INSERT INTO pub_imoti.act_type VALUES (%s, 'а')", ('10000800000000015553',), ('10000800000000015523',))
    run(c, "INSERT INTO pub_imoti.place_count VALUES ('2025-01-01', %s, %s, %s, %s)",
        (VARNA, '10000800000000015553', 4, 5), (VARNA, '10000800000000015553', 2, 2), (VARNA, '10000800000000015523', 4, 90))
    sql = """INSERT INTO pub_imoti.forced_sale (id, kind, price, currency, municipality_code, court, term_from, term_to,
             published_at, first_seen_at, gone_at) VALUES (%s, 'k', 1, 'EUR', %s, 'с', '2026-01-01', %s, '2026-03-10', now(), %s)"""
    run(c, sql, (1, VARNA, '2026-03-20', None), (2, VARNA, '2026-03-01', None), (3, VARNA, '2026-03-20', '2026-03-11'))


def pazar(c):
    run(c, "INSERT INTO pub_pazar.municipality_day VALUES ('2025-01-01', %s, 1, 1), ('2025-01-02', %s, 40, 6)",
        (eik(c, VARNA), eik(c, VARNA)))


def administracia(c):
    obl = 'Варна'
    run(c, """INSERT INTO pub_administracia.structure (category, row_key, name, district, municipality_code, staff_total,
              vacant_total, read_on) VALUES ('municipality_administrations', '1', 'Община Варна', %s, %s, 500, 20, '2026-12-01')""",
        (obl, VARNA))
    run(c, "INSERT INTO pub_administracia.source_state VALUES ('pitay', now(), '2026-12-02', 'ok', NULL, 1)", ())
    run(c, "INSERT INTO pub_administracia.institution (institution, municipality_code, total, refused) VALUES (%s, %s, %s, %s)",
        ('Община Варна', VARNA, 10, 1), ('Район', VARNA, 5, 0))


def zakoni(c):
    for n, day in ((1, '2025-03-01'), (2, '2025-09-09'), (3, '2026-01-05')):
        run(c, """INSERT INTO pub_zakoni.consultation (reg_num, number, name, level, opened, closes, days, short_term,
              short_term_applies, reason_given, policy_area, archived_area, institution_id, municipality_id, comment_count,
              files, source, source_url, raw_sha256, first_seen, last_seen)
              VALUES (%s, %s, 'К', 'local', %s, %s, 30, false, false, false, 'о', false, 1, %s, 0, 0, 's', 'u', 'h', %s, %s)""",
            (str(n), n, day, day, eik(c, VARNA), day, day))


def kontrol(c):
    run(c, """INSERT INTO pub_kontrol.audit_report (record_id, source, categories, title, url, publication_year, eik)
              VALUES (%s, 'nao', '{}', %s, 'https://www.bulnao.government.bg/', %s, %s)""",
        ('nao/1', 'Одит на община Варна', '2025', eik(c, VARNA)), ('nao/2', 'Друг', '2025', None))
    run(c, """INSERT INTO pub_kontrol.adfi_list VALUES ('l', 'adfi', '{}', 'Списък', 'https://adfi.example/', 'k', '2025',
              1, 'ok')""", ())
    run(c, """INSERT INTO pub_kontrol.inspection (record_id, source, categories, list_id, source_row, title, url, kind,
              auditee, eik, report_period, document_page, document_sha256, violations_count)
              VALUES ('i1', 'adfi', '{}', 'l', 1, 'Инспекция', 'https://adfi.example/1', 'k', 'Община Варна', %s,
              'януари 2024 - март 2025', 1, 'h', 3)""", (eik(c, VARNA),))


def trud(c):
    obl = c.execute("SELECT oblast_code FROM pub.municipality WHERE municipality_code = %s", (VARNA,)).fetchone()[0]
    run(c, "INSERT INTO pub_trud.unemployment VALUES ('2025-01-01', 'Варна', %s, 100, 0, 0, 0, 0, 0, 3.25, 0, '', 'u')",
        (obl,))


def sigurnost(c):
    nuts = c.execute("""SELECT o.nuts3_code FROM pub.municipality m JOIN pub.oblast o USING (oblast_code)
                        WHERE m.municipality_code = %s""", (VARNA,)).fetchone()[0]
    run(c, "INSERT INTO pub_sigurnost.structure VALUES (%s, 'ОДМВР Варна', 'oblast', %s, 1)", (nuts, nuts))
    run(c, "INSERT INTO pub_sigurnost.indicator VALUES ('per100k', 'х', 'х', 'rate', 'х', NULL, NULL, 1)", ())
    run(c, "INSERT INTO pub_sigurnost.source_table VALUES (2025, 'structures', 'r', 'h', 's', 't', 1, 0, NULL)", ())
    run(c, """INSERT INTO pub_sigurnost.crime_row VALUES (2025, 'structures', %s, 1, 'x', 'x', 0, NULL, true)""", (nuts,))
    run(c, """INSERT INTO pub_sigurnost.observation VALUES (2025, 'structures', %s, 1, 'per100k', 'year', '2025-01-01',
              '2025-12-31', 812.4, '812,4', 't', 'r', 'h')""", (nuts,))


ALL = (naselenie, byudzhet, tender, subsidii, evrofondove, obrazovanie, izbori, imoti, pazar, administracia, zakoni,
       kontrol, trud, sigurnost)


def everything(c):
    for seed in ALL:
        seed(c)
