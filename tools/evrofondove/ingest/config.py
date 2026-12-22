import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = 'evrofondove'
DATA = Path(os.environ.get('EVROFONDOVE_DATA', '/srv/prozrachnost/evrofondove'))
RAW = DATA / 'raw'
# the shared database of Прозрачност; this tool owns the schemas evrofondove_src, evrofondove and pub_evrofondove in it
DSN = os.environ.get('EVROFONDOVE_DSN', 'dbname=prozrachnost')

USER_AGENT = 'Prozrachnost/1.0 (+https://github.com/DenislavDenev/prozrachnost)'
# ИСУН refuses bursts: half a minute between two requests
PAUSE = float(os.environ.get('EVROFONDOVE_PAUSE', '30'))

SITE = 'https://2020.eufunds.bg'
CRITERIA_URL = SITE + '/api/v1.0/opendata/criteria'
PROGRAMME_URL = SITE + '/api/v1.0/opendata?ProgrammeId='
TOTALS_URL = SITE + '/bg/0/0/OperationalPrograms/ExportToXml'
# a programme that has not been read for this long is a problem
STALE_DAYS = 10
