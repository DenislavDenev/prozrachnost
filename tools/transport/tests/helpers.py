import datetime as dt
import io
import zipfile
from pathlib import Path

FIX = Path(__file__).resolve().parent / 'fixtures'
DAY = dt.date(2026, 12, 22)   # the day the fixtures were read
FIRST_AT, SECOND_AT = 1797968067, 1797968210   # the header times of the two realtime answers


def changed(name, old, new, data=None):
    """The fixture timetable with the first `old` of one of its files replaced."""
    source = zipfile.ZipFile(io.BytesIO(data or (FIX / 'gtfs' / 'static.zip').read_bytes()))
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        for item in source.namelist():
            text = source.read(item).decode('utf-8')
            if item == name:
                assert old in text
                text = text.replace(old, new, 1)
            z.writestr(item, text.encode('utf-8'))
    return out.getvalue()


def rt_bytes(name):
    return (FIX / 'rt' / f'{name}.pb').read_bytes()


def planned(feed, day=DAY):
    """What store.lookup gives the tracker, straight from the parsed timetable."""
    return {t: [(day, v[2], list(v[3]), list(v[4]))] for t, v in feed['trips'][day].items()}
