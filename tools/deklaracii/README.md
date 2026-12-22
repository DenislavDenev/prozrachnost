# Декларации

Какво декларират хората на публични длъжности: имоти, превозни средства, пари, задължения, вземания, доходи, дялове и участия в дружества, и договорите и свързаните лица от декларациите за интереси. Източникът е регистърът [register.cacbg.bg](https://register.cacbg.bg/), годините 2022-2026. Работи самостоятелно на порт 8047.

Страници: `/` (табло по категории), `/lica`, `/kategorii?k=<категория>`, `/deklaracii/<година>/<файл>`, `/druzhestva`, `/sources`, `/how`. Всяка таблица има CSV със същия обхват; лицата, дружествата и източниците са и в JSON.

Инструментът няма карта: за имот се пази общината, но брой имоти по общини не е показател за самата община. Няма и класации на хора.

## Какво не е в тази версия

- списъците с декларации с несъответствие (`2022f1`, `2023f1`, `2024f1`): на страницата има само връзка към тях;
- декларациите на магистратите в ИВСС и списъците с конфликти на интереси в Народното събрание;
- проследяване на едно лице през годините: регистърът не дава идентификатор на лицата (виж [methodology.md](docs/methodology.md));
- раздаване на данните през `tools/api`: регистърът не посочва лиценз.

## Данни

Инструментът е в общата база `prozrachnost` ([tools/danni](../danni/README.md)).

| Таблица | Какво е |
|---|---|
| `deklaracii_src.list_entry`, `declaration`, `decl_table`, `item` | приемната зона: прочетеното, ред по ред, с `load_id` |
| `deklaracii.entry` | редовете от годишните списъци; `gone_at` за ред, който вече го няма |
| `deklaracii.declaration`, `decl_table`, `item` | декларациите; променен файл получава нова версия, старата остава със `superseded_at` |
| `pub_deklaracii.*` | слоят за показване; страниците четат само него и `pub.*` |

Суровите XML са в `DEKLARACII_DATA/raw`. В тях има имена на трети лица, затова папката не се раздава.

## Команди

```bash
python -m ingest.run --step migrate                      # иска миграциите на tools/danni, поне 0008
python -m ingest.run --step index                        # годишните списъци (list.xml)
python -m ingest.run --step fetch --year 2026 --hours 6  # непрочетените декларации на една година
python -m ingest.run --step update                       # списъците и новите декларации на последната година
python -m ingest.run --step reparse --year 2026          # наново от запазените сурови файлове, без заявки
python -m ingest.run --step check
python -m ingest.run --step freshness
uvicorn app.main:app --port 8047
```

`fetch` приема и `--limit N`, а `--retry` чете наново отхвърлените файлове. Заявките са една по една, най-много една в секунда (`DEKLARACII_PAUSE` може само да ги разреди), с User-Agent `Prozrachnost/1.0 (+https://github.com/DenislavDenev/prozrachnost)`. Една година е около 18 000 файла, тоест над пет часа четене.

Изисквания: Python 3.13, PostgreSQL 17, пакетите от `requirements.txt`; `DEKLARACII_DSN` (по подразбиране `dbname=prozrachnost`), `DEKLARACII_DATA` (по подразбиране `/srv/prozrachnost/deklaracii`), `HUB_URL`, `TENDER_URL`. Тестовете ползват само база, чието име съдържа `test`, и папката `tools/danni` до инструмента:

```bash
DEKLARACII_TEST_DSN=dbname=deklaracii_test python -m pytest -q
DEKLARACII_TEST_DSN=dbname=deklaracii_test python tests/mutations.py
```

Без `DEKLARACII_TEST_DSN` тестовете на парсерите пак се изпълняват; тези с база се пропускат.

## Лични данни

Показва се само деклараторът, с длъжността, която регистърът му дава. Имената на съпруг, партньор, деца, страни по сделки, кредитори физически лица и свързани лица, адресите, номерата и свободният текст не се записват в таблиците. Подробностите са в [methodology.md](docs/methodology.md).
