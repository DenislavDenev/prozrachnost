# Труд и пенсии

Регистрираната безработица по области и месеци, пенсиите и обезщетенията по поделения на НОИ и средната годишна
заплата по области, с източник и дата за всяко число.

## Страници

| Адрес | Какво |
|---|---|
| `/` | изречение с водещите числа, равнище по месеци, пенсионери по години, таблици по области |
| `/karta` | карта: равнище на безработица (области), заплата (области, райони), пенсионери (области, райони, макрорайони) |
| `/bezrabotica` | всички колони по области за избран месец или историята на една област; CSV и JSON |
| `/oblasti/<код>` | безработица, заплата, пенсии и обезщетения на една област |
| `/pensii` | шестте набора на НОИ по поделения и години; CSV и JSON |
| `/zaplati` | заплати по области и райони; CSV и JSON |
| `/sources`, `/how` | източници и метод |

## Данни

Схемите `trud_src`, `trud` и `pub_trud` в общата база `prozrachnost` (правилата: [tools/danni](../danni/README.md)).
Източниците са в [docs/sources.md](docs/sources.md), проверките в [docs/methodology.md](docs/methodology.md).

```bash
python -m ingest.run --step migrate
python -m ingest.run --step az [--limit N]   # ръчните файлове и, ако е разрешено, сайтът на АЗ
python -m ingest.run --step noi              # от архива на Наблюдател
python -m ingest.run --step wages
python -m ingest.run --step freshness
uvicorn app.main:app --port 8035
```

Настройки: `TRUD_DSN`, `TRUD_DATA` (суровото и `inbox/`), `TRUD_ARCHIVE`, `TRUD_PAUSE`, `TRUD_AZ_INBOX`,
`TRUD_AZ_ROBOTS_OVERRIDE`, `HUB_URL`.

### Файловете на АЗ и robots.txt

`robots.txt` на az.government.bg забранява `/web/`, където са файловете. Без `TRUD_AZ_ROBOTS_OVERRIDE=1` стъпката чете
само страниците с връзките и не сваля файлове; отчетът ѝ брои чакащите месеци в `blocked_by_robots`, а свежестта
казва, че източникът не е четен. Файл, свален на ръка и сложен в `inbox/` като `ГГГГ-ММ-ei1.xlsx` (`.xls`, `.pdf`),
се приема със същите проверки.

## Тестове

```bash
TRUD_TEST_DSN="dbname=trud_test" python -m pytest -q
TRUD_TEST_DSN="dbname=trud_test" python tests/mutations.py
```
