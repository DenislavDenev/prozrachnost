# Енергия

Откъде идва токът по часове и вид централа (ЕСО), колко се потребява и какво е прогнозирано (ЕСО), и регулираната цена на природния газ по месеци (Булгаргаз, по решения на КЕВР). Работи самостоятелно на порт 8029.

Страници: `/` (табло), `/proizvodstvo` (по часове, дни и месеци), `/tovar`, `/ceni`, `/godini`, `/sources`, `/how`. Графиките четат `/api/series.json`, източниците са и в `/sources.json`. Таблиците имат CSV със същия обхват: `/proizvodstvo.csv`, `/tovar.csv`, `/tovar-chasove.csv`, `/ceni.csv`, `/godini.csv`, `/sources.csv`. Места няма, затова няма карта.

## Какво не е в тази версия

- **Борсовите цени на тока (ден напред).** IBEX забранява извличането и повторното ползване на базата си без съгласие ([уведомление за авторско право](https://ibex.bg/copyright-notice/)), а страниците с цените дават проверка за браузър, която не се заобикаля.
- **ENTSO-E** (цени, обмен, производство по тип): иска ключ след регистрация, какъвто още няма. `--step entsoe` се пропуска и казва защо; четенето се пише, когато има истински отговор за фикстура.
- **Внос и износ, помпи, зареждане на батерии.** Страницата за производството не ги дава, затова производството не се сверява с товара и разликата не се тълкува.
- **Регулираните цени на тока и топлинната енергия** от решенията на КЕВР.

## Данни

Инструментът е в общата база `prozrachnost` ([tools/danni](../danni/README.md)).

| Таблица | Какво е |
|---|---|
| `energia_src.load_row`, `gen_row`, `gas_row` | приемната зона: прочетеното, ред по ред, с `load_id` |
| `energia.load_hour`, `forecast_hour` | реализиран товар и прогноза по ден и пореден час |
| `energia.gen_hour`, `fuel` | производство по ден, час и вид централа |
| `energia.gas_price` | цената на газа по месец с решението на КЕВР |
| `pub_energia.*` | слоят за показване; страниците четат само него |

Поправка не презаписва: старият ред получава `superseded_at`. Нищо не се трие.

## Откъде се чете

Товарът и прогнозата идват от **архива на Наблюдател** (`ENERGIA_ARCHIVE`, `eso_load/`), не от второ сваляне: файл се ползва само ако sha256 му съвпада с реда в `index.jsonl`, а архив, който не е чел източника от 30 часа, спира стъпката. Производството и цената на газа се четат направо, с най-много една заявка на 5 секунди.

```bash
python -m ingest.run --step migrate      # иска миграциите на tools/danni, поне 0008
python -m ingest.run --step eso-load
python -m ingest.run --step eso-gen      # вчера, последните поправки и непрочетените дни от последните 10
python -m ingest.run --step eso-gen --backfill   # всички дни от 06.04.2021, които още ги няма (около 3 часа)
python -m ingest.run --step gas
python -m ingest.run --step entsoe       # пропуска се: няма ключ
python -m ingest.run --step check
python -m ingest.run --step freshness
uvicorn app.main:app --port 8029
```

Изисквания: Python 3.13, PostgreSQL 17, пакетите от `requirements.txt`; `ENERGIA_DSN` (по подразбиране `dbname=prozrachnost`), `ENERGIA_DATA` (по подразбиране `/srv/prozrachnost/energia`: суровите отговори), `ENERGIA_ARCHIVE` (по подразбиране `/srv/prozrachnost/nablyudatel`), `HUB_URL`. Тестовете ползват само база, чието име съдържа `test`, и папката `tools/danni` до инструмента:

```bash
ENERGIA_TEST_DSN=dbname=energia_test python -m pytest -q
ENERGIA_TEST_DSN=dbname=energia_test python tests/mutations.py
```

Без `ENERGIA_TEST_DSN` тестовете на парсерите пак се изпълняват; тези с база се пропускат.

Източниците са описани в [sources.md](docs/sources.md), проверките в [methodology.md](docs/methodology.md).
