import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = 'deklaracii'
DATA = Path(os.environ.get('DEKLARACII_DATA', '/srv/prozrachnost/deklaracii'))
RAW = DATA / 'raw'   # the original XML holds fields that are never shown: the folder is never published
# the shared database of Прозрачност; this tool owns the schemas deklaracii_src, deklaracii and pub_deklaracii in it
DSN = os.environ.get('DEKLARACII_DSN', 'dbname=prozrachnost')

USER_AGENT = 'Prozrachnost/1.0 (+https://github.com/DenislavDenev/prozrachnost)'
PAUSE = max(1.0, float(os.environ.get('DEKLARACII_PAUSE', '1')))   # never more than one request per second
BASE = 'https://register.cacbg.bg/'
YEARS = (2022, 2023, 2024, 2025, 2026)   # 2021/list.xml answers 404

# The server sends a wrong intermediate certificate (checked on 22.12.2026). The missing one is added for path
# building only, pinned by its sha256; the chain still has to end at a root the system trusts. See docs/sources.md.
INTERMEDIATE = ROOT / 'db' / 'ref' / 'sectigo-r36.pem'
INTERMEDIATE_SHA256 = '8c54c334b66ba4e426772af4a3f9136c19a1aec729fdb28c535c07a5a4ef22e0'
