import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = 'izbori'
DATA = Path(os.environ.get('IZBORI_DATA', '/srv/prozrachnost/izbori'))
RAW = DATA / 'raw'
# the shared database of Прозрачност; this tool owns the schemas izbori_src, izbori and pub_izbori in it
DSN = os.environ.get('IZBORI_DSN', 'dbname=prozrachnost')

USER_AGENT = 'Prozrachnost/1.0 (+https://github.com/DenislavDenev/prozrachnost)'
PAUSE = float(os.environ.get('IZBORI_PAUSE', '60'))   # seconds between two archives of ЦИК
SOURCE = 'https://results.cik.bg/'
