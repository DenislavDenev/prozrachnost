-- dataset: byudzhet.mf
-- title: Таблиците на МФ: вид, период, ресурс в data.egov.bg и сверка
-- key: kind, period_end
SELECT kind, period_end, uri, version, currency, reconciliation FROM pub_byudzhet.report
