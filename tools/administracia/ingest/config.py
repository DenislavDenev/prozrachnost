import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = 'administracia'
DATA = Path(os.environ.get('ADMINISTRACIA_DATA', '/srv/prozrachnost/administracia'))
RAW = DATA / 'raw'
# the shared database of Прозрачност; this tool owns the schemas administracia_src, administracia and pub_administracia
DSN = os.environ.get('ADMINISTRACIA_DSN', 'dbname=prozrachnost')

USER_AGENT = 'Prozrachnost/1.0 (+https://github.com/DenislavDenev/prozrachnost)'
PAUSE = float(os.environ.get('ADMINISTRACIA_PAUSE', '1'))   # seconds between two requests: one a second at most
TIMEOUT = 120   # pitay times out from some networks; a timeout is an error of the request, never "no such application"

PITAY = 'https://pitay.government.bg'
IISDA = 'https://iisda.government.bg'
OMBUDSMAN = 'https://www.ombudsman.bg/'
