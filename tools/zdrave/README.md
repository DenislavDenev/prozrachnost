# Здравни пари

Колко плаща Националната здравноосигурителна каса (НЗОК) на всяко лечебно заведение за болнична помощ, лекарства и медицински изделия, какво минава през СЕБРА и какво влиза и излиза от лекарствения списък. Работи самостоятелно на порт 8037.

Страници: `/` (табло), `/karta`, `/bolnici`, `/bolnitsa?r=<рег. №>`, `/sebra`, `/lekarstva`, `/sources`, `/how`. Графиките четат `/api/series.json`, картата `/api/karta.json`, източниците са и в `/sources.json`. Таблиците имат CSV със същия обхват.

Картата е по области, райони и макрорайони според РЗОК на лечебното заведение. Общини няма: отчетите на касата не дават община или ЕИК (виж [docs/sources.md](docs/sources.md)).

## Данни

Инструментът е в общата база `prozrachnost` ([tools/danni](../danni/README.md)).

| Таблица | Какво е |
|---|---|
| `zdrave_src.bmp_file`, `bmp_row`, `bmp_month`, `sebra_row`, `pls_row` | приемната зона: прочетеното от файловете, ред по ред, с `load_id` |
| `zdrave.report`, `report_row`, `report_month` | всеки отчет (вид плащане и дата) с редовете на лечебните заведения и колоните по месеци |
| `zdrave.sebra` | блокът на НЗОК в СЕБРА по ден и код |
| `zdrave.pls_file`, `pls_product` | прочетените лекарствени списъци и продуктите им |
| `zdrave.rzok` | 28-те РЗОК и областта на всяка |
| `pub_zdrave.*` | слоят за показване; страниците четат само него и `pub.*` |

Поправка не презаписва старата стойност: старият ред получава `superseded_at`. Нищо не се трие.

## Стъпки

```bash
python -m ingest.run --step migrate      # иска миграциите на tools/danni, поне 0008
python -m ingest.run --step bmp          # новите отчети по болници (страниците за тази и миналата година)
python -m ingest.run --step sebra
python -m ingest.run --step pls
python -m ingest.run --step check
python -m ingest.run --step freshness
```

Всяко пускане чете новите файлове и наново най-новия. `--backfill` взема всички непрочетени файлове (отчетите от 2015 г., СЕБРА от 2012 г., списъците от 2023 г.); `--limit N` ги разделя на порции от най-старите напред, а `--retry` прочита отново отхвърлените. Един PDF на болничната помощ се разчита за 2 до 11 секунди, затова първото зареждане е на порции и нощем.

Променливи: `ZDRAVE_DSN` (по подразбиране `dbname=prozrachnost`), `ZDRAVE_DATA` (суровите файлове и обратната връзка), `ZDRAVE_PAUSE` (секунди между две заявки, поне 1), `ZDRAVE_FEEDBACK`, `HUB_URL`.

Сайтът:

```bash
uvicorn app.main:app --port 8037
```

## Проверки

```bash
ZDRAVE_TEST_DSN='host=localhost user=postgres password=postgres dbname=zdrave_test' python -m pytest
python tests/mutations.py     # със същата променлива
```

Тестовете на разчитането работят без база. Тези, които искат база, се пропускат без `ZDRAVE_TEST_DSN`; CI не приема пропуснати тестове. Правилата са описани в [docs/methodology.md](docs/methodology.md).
