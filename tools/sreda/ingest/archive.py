"""The archive of Наблюдател, read only: index.jsonl says what was stored when, state/<source>.json how the last run of
a source went. A file is used only when its content matches the sha256 of its line (pipeline.register_raw), and
nothing is built from an archive that has not read its source for STALE_HOURS."""
import datetime as dt
import json

from .config import ARCHIVE, STALE_HOURS


class ArchiveError(RuntimeError):
    """The archive is missing, stale or damaged. Nothing is built from it."""


def stamp(text):
    return dt.datetime.fromisoformat(text.replace('Z', '+00:00'))


def state(source, root=None):
    try:
        return json.loads(((root or ARCHIVE) / 'state' / f'{source}.json').read_text(encoding='utf-8'))
    except (OSError, ValueError) as e:
        raise ArchiveError(f'състоянието на архива за {source} не се чете: {e}') from None


def check_fresh(source, part=None, now=None, root=None, read_before=None):
    """The time the archive last read `source` well. `part` is one address of a source that reads several (the earthquakes
    are one of `urls`): a run fails when any of them does, and the message names the ones that failed. `read_before`
    is the message of a failure that is raised only after what is needed here has been read (a data set of the portal
    that is gone does not make the air data of ИАОС old)."""
    st = state(source, root)
    ok = st.get('last_ok')
    failed, error = st.get('last_error_at'), st.get('last_error') or ''
    if failed and (not ok or failed >= ok):
        if part and f'{part}:' not in error:
            ok = failed   # that run failed for another address; this one was read
        if read_before and read_before in error:
            ok = failed
    if not ok:
        raise ArchiveError(f'архивът още не е чел {part or source}')
    t = stamp(ok)
    now = now or dt.datetime.now(dt.timezone.utc)
    if now - t > dt.timedelta(hours=STALE_HOURS):
        raise ArchiveError(f'архивът е чел {part or source} за последно на {t:%d.%m.%Y %H:%M} UTC, преди повече от {STALE_HOURS} часа')
    return t


def index(source, root=None):
    """The lines of one source in the order they were written: {'at', 'source', 'key', 'file', 'sha256', 'bytes'}."""
    path = (root or ARCHIVE) / 'index.jsonl'
    if not path.is_file():
        raise ArchiveError(f'в {path.parent} няма index.jsonl')
    mark = f'"source": "{source}"'
    with open(path, encoding='utf-8') as f:
        for line in f:
            # a line cut off while the archive writes it has no end and is read next time
            if mark in line and line.endswith('\n'):
                yield json.loads(line)


def latest(source, keys, root=None):
    """{key: its newest line} for the keys asked for."""
    out = {}
    for line in index(source, root):
        if line['key'] in keys:
            out[line['key']] = line
    return out


def path_of(line, root=None):
    return (root or ARCHIVE) / line['file']
