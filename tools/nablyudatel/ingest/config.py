import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = "nablyudatel"
# the sanitised sweeps of the catalogue; not inside the archive, whose folders are all sources of the archive
RAW = Path(os.environ.get("NABLYUDATEL_DATA", "/srv/prozrachnost/nablyudatel-data")) / "raw"
ARCHIVE = Path(os.environ.get("ARHIV_DIR", "/srv/prozrachnost/nablyudatel"))
DSN = os.environ.get("NABLYUDATEL_DSN") or "dbname=prozrachnost"
HUB_URL = os.environ.get("NABLYUDATEL_HUB", "https://prozrachnost.denev.work").rstrip("/")
