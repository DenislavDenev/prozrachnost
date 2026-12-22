import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = 'obshtina'
DATA = Path(os.environ.get('OBSHTINA_DATA', '/opt/obshtina/data'))
# the shared database of Прозрачност; this tool owns obshtina_src, obshtina and pub_obshtina in it and reads pub_*
DSN = os.environ.get('OBSHTINA_DSN', 'dbname=prozrachnost')
