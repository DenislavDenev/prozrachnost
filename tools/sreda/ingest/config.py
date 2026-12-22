import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = 'sreda'
DATA = Path(os.environ.get('SREDA_DATA', '/srv/prozrachnost/sreda'))
RAW = DATA / 'raw'
# the shared database of Прозрачност; this tool owns the schemas sreda_src, sreda and pub_sreda in it
DSN = os.environ.get('SREDA_DSN', 'dbname=prozrachnost')
# the archive of Наблюдател: the earthquakes and the air datasets of data.egov.bg are read from it, never fetched twice
ARCHIVE = Path(os.environ.get('SREDA_ARCHIVE', '/srv/prozrachnost/nablyudatel'))
# an archive that has not read its source for this long is not built from
STALE_HOURS = 30

USER_AGENT = 'Prozrachnost/sreda'
PAUSE = float(os.environ.get('SREDA_PAUSE', '3'))   # seconds between two requests to the same source

FIRES_URL = 'https://www.iag.bg/fires/lang/1/index'
GAMMA_URL = 'https://bnra.bg/bg/byuletin-za-gama-fona/'
QUAKES_URL = 'https://ndc.niggg.bas.bg/data.xml'
AIR_URL = 'https://data.egov.bg/'
DATASET_URL = 'https://data.egov.bg/data/view/'   # + uri of the dataset
