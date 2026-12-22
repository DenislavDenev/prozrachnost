# Околна среда

Превишенията на замърсителите във въздуха (ИАОС), земетресенията (НИГГГ-БАН), горските пожари по месеци и области (ИАГ) и радиационният гама фон (АЯР). Работи самостоятелно на порт 8020.

Страници: `/` (табло), `/karta`, `/vazduh`, `/vazduh/stantsiya?s=<име>`, `/zemetreseniya`, `/pozhari`, `/radiatsiya`, `/sources`, `/how`. Графиките четат `/api/series.json`, картата `/api/karta.json`, източниците са и в `/sources.json`. Таблиците имат CSV със същия обхват.

Картата има три показателя: земетресенията от последните 30 дни като кръгове, опожарената горска площ и броя на горските пожари по области, райони и макрорайони. Извън България данни няма, затова няма обхват „Европа“.

## Какво не е в тази версия

- почасовите стойности на въздуха и картата на ИАОС на живо (`eea.government.bg/kav`): сертификатът на сайта не минава проверка, а проверките не се изключват;
- европейските почасови данни на EEA и мониторингът на водите: следващ етап;
- API изгледи: наборът за въздуха може да се раздава (CC0 и CC BY), но изгледи в `tools/api` още няма.

## Данни

Инструментът е в общата база `prozrachnost` ([tools/danni](../danni/README.md)).

| Таблица | Какво е |
|---|---|
| `sreda_src.niggg_event`, `iag_row`, `gamma_row`, `air_bulletin`, `air_bulletin_row`, `air_stat_row` | приемната зона: прочетеното от източниците, ред по ред, с `load_id` |
| `sreda.quake` | всяко земетресение, видяно в архива; `gone_at` за събитие, което НИГГГ е махнала, докато още трябваше да е в списъка |
| `sreda.fire_month`, `fire_oblast`, `fire_breakdown` | пожарите по месец; областите и разбивките на ИАГ |
| `sreda.gamma_reading` | гама фонът по станция и ден; дума вместо число („сервиз“) е бележка, не нула |
| `sreda.air_day`, `air_exceedance`, `air_stat` | дните с бюлетин, превишенията и тримесечните обобщения |
| `pub_sreda.*` | слоят за показване; страниците четат само него и `pub.*` |

Поправка не презаписва старата стойност: старият ред получава `superseded_at`. Нищо не се трие.

## Откъде се чете

Земетресенията и въздухът идват от **архива на Наблюдател** (`SREDA_ARCHIVE`), а не от второ сваляне: `niggg/<дата>.<sha12>.xml` и `egov/…`. Списъкът с наборите на ИАОС е в `egov/iaos/_catalog/`. Файл се ползва само ако sha256 му съвпада с реда в `index.jsonl`, а архив, който не е чел източника от 30 часа, спира стъпката. Пожарите и гама фонът се четат направо, с един въпрос на 3 секунди, с честен User-Agent `Prozrachnost/sreda`.

```bash
python -m ingest.run --step migrate      # иска миграциите на tools/danni, поне 0008
python -m ingest.run --step quakes
python -m ingest.run --step fires        # месеците, които още не са четени, и последните три
python -m ingest.run --step fires --backfill   # всички от 2010 г. наново (около 200 заявки)
python -m ingest.run --step gamma
python -m ingest.run --step air
python -m ingest.run --step check
python -m ingest.run --step freshness
uvicorn app.main:app --port 8020
```

Изисквания: Python 3.13, PostgreSQL 17, пакетите от `requirements.txt`; `SREDA_DSN` (по подразбиране `dbname=prozrachnost`), `SREDA_DATA` (по подразбиране `/srv/prozrachnost/sreda`: суровите отговори), `SREDA_ARCHIVE` (по подразбиране `/srv/prozrachnost/nablyudatel`), `HUB_URL`. Тестовете ползват само база, чието име съдържа `test`, и папката `tools/danni` до инструмента:

```bash
SREDA_TEST_DSN=dbname=sreda_test python -m pytest -q
SREDA_TEST_DSN=dbname=sreda_test python tests/mutations.py
```

Без `SREDA_TEST_DSN` тестовете на парсерите пак се изпълняват; тези с база се пропускат.

Източниците са описани в [sources.md](docs/sources.md), проверките в [methodology.md](docs/methodology.md). Контурите са от Eurostat GISCO, © EuroGeographics за административните граници.
