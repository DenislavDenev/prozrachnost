import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = 'transport'
DATA = Path(os.environ.get('TRANSPORT_DATA', '/srv/prozrachnost/transport'))
RAW = DATA / 'raw'
# a sample of the realtime answers, one an hour, removed after RT_RAW_DAYS
RT_RAW = DATA / 'rt-raw'
RT_RAW_DAYS = 7
# the shared database of Прозрачност; this tool owns the schemas transport_src, transport and pub_transport in it
DSN = os.environ.get('TRANSPORT_DSN', 'dbname=prozrachnost')
# the archive of Наблюдател: the timetable (GTFS) of Sofia is read from it, never fetched twice
ARCHIVE = Path(os.environ.get('TRANSPORT_ARCHIVE', '/srv/prozrachnost/nablyudatel'))
# an archive that has not read its source for this long is not built from
STALE_HOURS = 30

USER_AGENT = 'Prozrachnost/1.0 (+https://github.com/DenislavDenev/prozrachnost)'

TRIP_UPDATES_URL = 'https://gtfs.sofiatraffic.bg/api/v1/trip-updates'
STATIC_URL = 'https://gtfs.sofiatraffic.bg/api/v1/static'
DATASET_URL = 'https://urbandata.sofia.bg/dataset/gtfs-static'
RT_DATASET_URL = 'https://urbandata.sofia.bg/dataset/gtfs-trip-updates'
LICENCE = 'CC BY-SA'
LICENCE_URL = 'https://opendefinition.org/licenses/cc-by-sa/'
ATTRIBUTION = 'Столична община, Център за градска мобилност (CC BY-SA)'

POLL_SECONDS = int(os.environ.get('TRANSPORT_POLL', '30'))
FLUSH_SECONDS = 600
# the detail (one row per trip and service day) is kept this long; the sums by day stay
DETAIL_DAYS = 90
