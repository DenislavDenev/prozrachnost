import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = 'zdrave'
DATA = Path(os.environ.get('ZDRAVE_DATA', '/srv/prozrachnost/zdrave'))
RAW = DATA / 'raw'
# the shared database of Прозрачност; this tool owns the schemas zdrave_src, zdrave and pub_zdrave in it
DSN = os.environ.get('ZDRAVE_DSN', 'dbname=prozrachnost')

USER_AGENT = 'Prozrachnost/1.0 (+https://github.com/DenislavDenev/prozrachnost)'
PAUSE = max(1.0, float(os.environ.get('ZDRAVE_PAUSE', '1.5')))   # seconds between two requests to the same source

SITE = 'https://www.nhif.bg'
BMP_URL = SITE + '/bg/hospitals/bmp/{year}'
SEBRA_URL = SITE + '/bg/nzok/financial_report/sebra'
PLS_URL = SITE + '/bg/medicine_food/medical-list/{year}'

FIRST_YEAR = 2015      # the pages of 2012-2014 answer 404 (22.12.2026)
PLS_FIRST_YEAR = 2023  # older lists are in other layouts and are not read
