# Администрация и ЗДОИ

Заявленията за достъп до обществена информация по институции и спазването на сроковете (pitay.government.bg), структурите на администрацията с щата им (ИИСДА) и жалбите до Омбудсмана. Работи самостоятелно на порт 8039.

Страници: `/` (табло), `/karta`, `/zdoi`, `/zdoi/institutsiya?i=<име>`, `/administracii`, `/ombudsman`, `/sources`, `/how`. Графиките четат `/api/series.json`, картата `/api/karta.json`, източниците са и в `/sources.json`. Таблиците имат CSV със същия обхват.

Картата показва общинските администрации по общини и области: щат, дял незаети места, брой заявления и дял непроизнесени в срок. Данни извън България няма.

Източниците, границите им и проверките са в [docs/sources.md](docs/sources.md) и [docs/methodology.md](docs/methodology.md).

## Какво не е в тази версия

- щатът по години: той е само в PDF годишните доклади за състоянието на администрацията;
- обжалванията на отказите в административните съдилища: данните за тях са в „Правосъдие“;
- API изгледи и раздаване на наборите: източниците не обявяват лиценз за повторна употреба.

## Данни

Инструментът е в общата база `prozrachnost` ([tools/danni](../danni/README.md)).

| Таблица | Какво е |
|---|---|
| `administracia_src.pitay_application`, `pitay_list_row`, `pitay_stat`, `pitay_counter`, `iisda_structure`, `ombudsman_row` | приемната зона, ред по ред, с `load_id` |
| `administracia_src.crawl`, `ombudsman_month` | докъде е стигнало обхождането |
| `administracia.application`, `listed` | заявлението от своята страница и от списъка; без никакъв свободен текст |
| `administracia.stat`, `counter` | статистиката и броячите на платформата |
| `administracia.structure` | структурите с щата и незаетите места |
| `administracia.complaint` | редовете от регистъра на Омбудсмана, без имена |
| `pub_administracia.*` | слоят за показване; страниците четат само него и `pub.*` |

Поправка не презаписва старата стойност: старият ред получава `superseded_at`. Нищо не се трие.

## Стъпки

```bash
python -m ingest.run --step migrate      # иска миграциите на tools/danni, поне 0008
python -m ingest.run --step foi-stats    # броячите и двете статистики на платформата
python -m ingest.run --step foi-list     # списъкът на всички заявления (около 1150 страници)
python -m ingest.run --step foi-detail --limit 3600 --minutes 80   # част от страниците на заявленията
python -m ingest.run --step foi-rss      # новите и променените
python -m ingest.run --step iisda        # регистърът (около 700 заявки)
python -m ingest.run --step ombudsman --limit 12   # без --limit: всички непрочетени месеци от 2005 г.
python -m ingest.run --step check
python -m ingest.run --step freshness
uvicorn app.main:app --port 8039
```

**Пълното обхождане** на около 23 800 номера отнема няколко нощи при една заявка в секунда. `foi-detail` чете първо никога нечетените, най-новите напред, и спира по брой или по време; следващото пускане продължава оттам. Докато не са прочетени всички, страниците казват колко са прочетени и сроковете са само по тях.

Изисквания: Python 3.13, PostgreSQL 17, пакетите от `requirements.txt`; `ADMINISTRACIA_DSN` (по подразбиране `dbname=prozrachnost`), `ADMINISTRACIA_DATA` (по подразбиране `/srv/prozrachnost/administracia`), `ADMINISTRACIA_PAUSE` (секунди между заявките, по подразбиране 1), `ADMINISTRACIA_FEEDBACK`, `HUB_URL`. Тестовете ползват само база, чието име съдържа `test`, и папката `tools/danni` до инструмента:

```bash
ADMINISTRACIA_TEST_DSN=dbname=administracia_test python -m pytest -q
ADMINISTRACIA_TEST_DSN=dbname=administracia_test python tests/mutations.py
```
