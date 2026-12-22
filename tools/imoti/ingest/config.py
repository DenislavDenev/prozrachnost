import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = 'imoti'
DATA = Path(os.environ.get('IMOTI_DATA', '/srv/prozrachnost/imoti'))
RAW = DATA / 'raw'
# the shared database of Прозрачност; this tool owns the schemas imoti_src, imoti and pub_imoti in it
DSN = os.environ.get('IMOTI_DSN', 'dbname=prozrachnost')
# the archive of Наблюдател: the extracts of the property register are read from it, never fetched again
ARCHIVE = Path(os.environ.get('IMOTI_ARCHIVE', '/srv/prozrachnost/nablyudatel'))
# an archive that has not read data.egov.bg for this long is not built from
STALE_HOURS = 30

USER_AGENT = 'Prozrachnost/1.0 (+https://github.com/DenislavDenev/prozrachnost)'
PAUSE = float(os.environ.get('IMOTI_PAUSE', '3'))   # seconds between two requests to the same source

DATASET = '9391b0c9-cbf5-449b-a936-56dd55f0591e'
DATASET_URL = 'https://data.egov.bg/data/view/' + DATASET
SALES_URL = 'https://sales.bcpea.org/properties'
SALES_PAGE_SIZE = 36
