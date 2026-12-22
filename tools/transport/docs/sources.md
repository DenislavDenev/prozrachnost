# Източници на Транспорт

Проверено на 22.12.2026.

## GTFS static

`https://gtfs.sofiatraffic.bg/api/v1/static`, ZIP около 22 MB: `routes`, `stops`, `trips`, `stop_times` (около 1 милион реда),
`calendar_dates` (без `calendar.txt`), `feed_info`. 207 линии и 4800 спирки. `HEAD` дава 405. Обновява се ежедневно
(`feed_start_date` е денят). Чете се от архива на Наблюдател (`gtfs_sofia`), не се сваля втори път.

Колоните на петте прочетени файла са фиксирани в `ingest/gtfs.py`; друга колона спира четенето.

## GTFS-RT trip-updates

`https://gtfs.sofiatraffic.bg/api/v1/trip-updates`, около 480 KB, пълен набор. На 22.12.2026 в 21:34: 706 курса и 13 492
прогнози; всички 706 курса са намерени в разписанието. Всеки запис има `trip_id`, `route_id` и за всяка предстояща спирка
`stop_id` и час (`delay` и `stop_sequence` не се дават). Метрото (`route_type` 1) не присъства.

`vehicle-positions` и `alerts` не се четат: позициите не са нужни за закъсненията, съобщенията още не се показват.

## Лиценз

`package_show` в `urbandata.sofia.bg` дава `license_id = cc-by-sa` за `gtfs-static` и `gtfs-trip-updates`. Публикуван лимит за
заявки не е намерен; четем по една заявка на 30 s с честен User-Agent. При 403, 404 и 429 услугата чака поне 10 минути.
