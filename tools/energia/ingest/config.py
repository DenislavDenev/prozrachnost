import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = 'energia'
DATA = Path(os.environ.get('ENERGIA_DATA', '/srv/prozrachnost/energia'))
RAW = DATA / 'raw'
# the shared database of Прозрачност; this tool owns the schemas energia_src, energia and pub_energia in it
DSN = os.environ.get('ENERGIA_DSN', 'dbname=prozrachnost')
# the archive of Наблюдател: the load of ЕСО is read from it, never fetched twice
ARCHIVE = Path(os.environ.get('ENERGIA_ARCHIVE', '/srv/prozrachnost/nablyudatel'))
# an archive that has not read its source for this long is not built from
STALE_HOURS = 30

USER_AGENT = 'Prozrachnost/1.0 (+https://github.com/DenislavDenev/prozrachnost)'
PAUSE = float(os.environ.get('ENERGIA_PAUSE', '5'))   # seconds between two requests to the same source

LOAD_URL = 'https://www.eso.bg/doc/?460'
GEN_URL = 'https://www.eso.bg/doc/?generation_per_day&date='   # + DD.MM.YYYY
GAS_URL = 'https://www.bulgargaz.bg/bg/regulated-prices'
