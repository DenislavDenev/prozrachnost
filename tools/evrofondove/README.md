# Еврофондове

Проектите с европейско финансиране от публичния модул на ИСУН: стойност, реално изплатени суми, бенефициент, партньори, място на изпълнение, договорите с изпълнители и подизпълнителите. Работи самостоятелно на порт 8041.

Страници: `/` (табло), `/karta`, `/proekti`, `/proekt/<номер>`, `/organizatsii` (бенефициенти, изпълнители, подизпълнители), `/organizatsii/<ЕИК>`, `/sources`, `/how`. JSON: `/api/karta.json`, `/api/obshtini/<код>.json`, `/sources.json`. Таблиците имат CSV със същия обхват.

Картата брои проектите с място на изпълнение в общината, областта, района или макрорайона. ИСУН не дава разбивка на сумата по места, затова на картата няма пари. Националните проекти (място „България“) не са на картата.

## Какво не е в тази версия

- мрежата бенефициент ↔ изпълнител като рисунка: двойките са в таблици на страницата на организацията;
- API изгледи: източникът не посочва лиценз, затова данните се показват, но не се раздават;
- филтър по година на картата и графика във времето;
- Програмата за развитие на селските райони (API-то на ИСУН дава 12 151 от 17 126 проекта) и „Храни“ 2014-2020 (сайтът отказва заявката): не се публикуват и се отчитат на страницата „Източници“.

## Данни

Инструментът е в общата база `prozrachnost` ([tools/danni](../danni/README.md)). Сумите са в евро, както ги показва ИСУН.

| Таблица | Какво е |
|---|---|
| `evrofondove_src.project`, `contract`, `entity` | последният приет прочит на всяка програма (суровите файлове пазят всички) |
| `evrofondove.programme` | програмите и собствените общи редове на ИСУН за тях |
| `evrofondove.project`, `contract`, `entity` | с история: поправка получава `superseded_at`, изчезнал запис `gone_at` |
| `evrofondove.project_place` | мястото на изпълнение, разчетено по `core.oblast` и `core.municipality` |
| `pub_evrofondove.*` | слоят за показване; страниците четат само него и `pub.*` |

## Стъпки

```bash
python -m ingest.run --step migrate           # иска миграциите на tools/danni, поне 0009
python -m ingest.run --step fetch             # всички програми, 30 s между заявките
python -m ingest.run --step fetch --period 3  # само програмите 2021-2027
python -m ingest.run --step fetch --programme 1
python -m ingest.run --step check
python -m ingest.run --step freshness
uvicorn app.main:app --port 8041
```

Настройки: `EVROFONDOVE_DSN`, `EVROFONDOVE_DATA` (суровото е в `raw/`), `EVROFONDOVE_PAUSE`, `EVROFONDOVE_FEEDBACK`, `TENDER_URL`, `HUB_URL`.

## Тестове

```bash
EVROFONDOVE_TEST_DSN=dbname=evrofondove_test python -m pytest -q
EVROFONDOVE_TEST_DSN=dbname=evrofondove_test python tests/mutations.py
```

Източникът, проверките и ограниченията: [docs/sources.md](docs/sources.md), [docs/methodology.md](docs/methodology.md).
