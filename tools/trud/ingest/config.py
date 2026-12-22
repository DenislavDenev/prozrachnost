import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = 'trud'
DATA = Path(os.environ.get('TRUD_DATA', '/srv/prozrachnost/trud'))
RAW = DATA / 'raw'
# the shared database of Прозрачност; this tool owns the schemas trud_src, trud and pub_trud in it
DSN = os.environ.get('TRUD_DSN', 'dbname=prozrachnost')
# the archive of Наблюдател: the datasets of НОИ on data.egov.bg are read from it, never fetched twice
ARCHIVE = Path(os.environ.get('TRUD_ARCHIVE', '/srv/prozrachnost/nablyudatel'))
STALE_HOURS = 30

USER_AGENT = 'Prozrachnost/1.0 (+https://github.com/DenislavDenev/prozrachnost)'
PAUSE = float(os.environ.get('TRUD_PAUSE', '2'))   # seconds between two requests to the same source

AZ_LIST_URL = 'https://www.az.government.bg/stats/2/'
AZ_ROBOTS_URL = 'https://www.az.government.bg/robots.txt'
AZ_SINCE = (2019, 1)
# robots.txt of АЗ disallows /web/, where its files are. They are fetched only when the owner has said so.
AZ_ROBOTS_OVERRIDE = os.environ.get('TRUD_AZ_ROBOTS_OVERRIDE') == '1'
# files a person has saved by hand, named <year>-<month>-ei1.<xlsx|xls|pdf>
AZ_INBOX = Path(os.environ.get('TRUD_AZ_INBOX', str(DATA / 'inbox')))
NSI_WAGE_URL = 'https://www.nsi.bg/sites/default/files/files/data/timeseries/Labour_2.2.2_EUR.xlsx'
NSI_PAGE = 'https://www.nsi.bg/statistical-data/173/559'
NOI_PAGE = 'https://data.egov.bg/data/view/'   # + uri of the dataset
