# Избори

Резултатите от изборите по общини, населени места и секции от файловете за повторно ползване на Централната избирателна комисия. Работи самостоятелно на порт 8043.

Страници: `/` (табло), `/karta`, `/rezultati` (с `e`, `o`, `obsht`), `/sektsia?e=&id=`, `/myasto?ekatte=`, `/signali`, `/preferentsii`, `/sources`, `/how`. Картата чете `/api/karta.json`, графиките `/api/series.json`, източниците са и в `/sources.json`. За другите инструменти: `/api/obshtini/<ид на общината>.json`. Таблиците имат CSV (и `/sektsia.csv`, `/myasto.csv`).

## Какво има

| Избори | Дата |
|---|---|
| Народно събрание | 11.07.2021, 14.11.2021, 02.10.2022, 02.04.2023, 09.06.2024, 27.10.2024 (след преброяването по решение на КС), 19.04.2026 |
| Президент, двата тура | 14 и 21.11.2021, 25.10 и 01.11.2026 |
| Европейски парламент | 09.06.2024 |

Списъкът е в [db/ref/elections.csv](db/ref/elections.csv). Не се четат: местните избори (отделни листи за всяка община), изборите от 04.04.2021 (по-стар формат) и частичните местни избори от 18.10.2026 (ЦИК не е публикувала машинночетими файлове).

## Данни

Инструментът е в общата база `prozrachnost` ([tools/danni](../danni/README.md)).

| Таблица | Какво е |
|---|---|
| `izbori_src.section`, `party`, `candidate`, `preference` | приемната зона: един архив на ЦИК е едно зареждане |
| `izbori.election` | изборите от `db/ref/elections.csv` |
| `izbori.section` | секциите: ЕКАТТЕ, протокол, гласове по партия [общо, хартия, машини] |
| `izbori.party`, `turnout`, `result`, `preference` | партиите по брой гласове и сборовете по страна, чужбина, МИР, област и община |
| `izbori.signal` | необичайни стойности |
| `pub_izbori.*` | слоят за показване; страниците четат само него и `pub.*` |

Личните данни са само имената на кандидатите в листите, в тази им роля (решение в `tools/danni/db/persons.toml`). Членовете на комисии не се четат. Наборът се показва, но не се раздава: ЦИК не посочва лиценз за повторна употреба (виж [sources.md](docs/sources.md)).

## Стъпки

```bash
python -m ingest.run --step migrate                       # иска миграциите на tools/danni, поне 0009
python -m ingest.run --step read                          # непрочетените избори и трите най-нови
python -m ingest.run --step read --election pe202604      # един избор
python -m ingest.run --step read --election pe202604 --file export.zip   # от вече свален архив
python -m ingest.run --step read --all                    # всички наново
python -m ingest.run --step check
python -m ingest.run --step freshness
uvicorn app.main:app --port 8043
```

Архивите са общо около 500 MB; между две заявки към ЦИК има 60 секунди (`IZBORI_PAUSE`). Изисквания: Python 3.13, PostgreSQL 17, пакетите от `requirements.txt`; `IZBORI_DSN` (по подразбиране `dbname=prozrachnost`), `IZBORI_DATA` (по подразбиране `/srv/prozrachnost/izbori`: суровите архиви), `HUB_URL`.

Тестовете ползват само база, чието име съдържа `test`, и папката `tools/danni` до инструмента:

```bash
IZBORI_TEST_DSN=dbname=izbori_test python -m pytest -q
IZBORI_TEST_DSN=dbname=izbori_test python tests/mutations.py
```

Без `IZBORI_TEST_DSN` тестовете на парсера пак се изпълняват; тези с база се пропускат. Фикстурите са изрязани редове от истинските архиви.

Проверките са описани в [methodology.md](docs/methodology.md). Контурите са от Eurostat GISCO, © EuroGeographics за административните граници.
