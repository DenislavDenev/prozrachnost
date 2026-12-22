import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = 'pravosadie'
DATA = Path(os.environ.get('PRAVOSADIE_DATA', '/srv/prozrachnost/pravosadie'))
RAW = DATA / 'raw'
# the shared database of Прозрачност; this tool owns the schemas pravosadie_src, pravosadie and pub_pravosadie in it
DSN = os.environ.get('PRAVOSADIE_DSN', 'dbname=prozrachnost')

USER_AGENT = 'Prozrachnost/1.0 (+https://github.com/DenislavDenev/prozrachnost)'
PAUSE = float(os.environ.get('PRAVOSADIE_PAUSE', '1.1'))   # seconds between two requests

VSS_INDEX = 'https://vss.justice.bg/page/view/7820'
VSS_HOST = 'https://vss.justice.bg/'
VSS_FIRST_YEAR = 2008
VSS_TABLES = 34          # the tables of one year, as the index page lists them
PRB_UI = 'https://opendata.prb.bg/odp-ui/'
PRB_API = 'https://opendata.prb.bg/odp-rest/odp/report/'
