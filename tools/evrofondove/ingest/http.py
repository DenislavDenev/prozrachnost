"""One connection's manners towards ИСУН: one request at a time, PAUSE between them, long waits after a refusal.

The site sometimes answers HTTP 200 with a page "Request Rejected" instead of the data. That is a refusal: we wait
and ask again twice, then stop. Nothing else is tried (no browser, no other address, no other User-Agent).
403 is final. Certificates are always checked. The answer is kept gzipped, so the largest programmes stay small in
memory."""
import gzip
import io
import time
import urllib.error
import urllib.request

from .config import PAUSE, USER_AGENT
from .pipeline import ShapeError, network_wait

WAITS = (120, 600)


class Refused(Exception):
    """The source does not give the data to us now."""


_last = [0.0]


def _once(url, kind, timeout):
    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT, 'Accept': f'application/{kind}',
                                                   'Accept-Encoding': 'gzip'})
    with urllib.request.urlopen(request, timeout=timeout) as r:
        content_type = r.headers.get('Content-Type', '')
        source = gzip.GzipFile(fileobj=r) if r.headers.get('Content-Encoding') == 'gzip' else r
        if kind not in content_type:
            head = source.read(4096)
            if b'Request Rejected' in head:
                raise Refused(f'сайтът отказва достъп (Request Rejected): {url}')
            raise ShapeError(f'{url}: очаквано {kind}, получено {content_type or "без тип"}')
        out = io.BytesIO()
        with gzip.GzipFile(fileobj=out, mode='wb', mtime=0) as w:
            while chunk := source.read(1 << 20):
                w.write(chunk)
        return out.getvalue()


def fetch(url, kind='json', timeout=600, waits=WAITS, sleep=time.sleep, once=_once):
    """The answer of a GET, gzipped. `kind` is the content type that must come back (json or xml)."""
    with network_wait():
        for attempt in range(len(waits) + 1):
            sleep(max(0.0, _last[0] + PAUSE - time.monotonic()))
            try:
                return once(url, kind, timeout)
            except Refused:
                if attempt == len(waits):
                    raise
                wait = waits[attempt]
            except urllib.error.HTTPError as e:
                if e.code == 403:
                    raise Refused(f'403 {url}') from e
                if (e.code != 429 and e.code < 500) or attempt == len(waits):
                    raise
                retry = e.headers.get('Retry-After') if e.headers else None
                wait = min(int(retry), 3600) if retry and retry.isdigit() else waits[attempt]
            except (urllib.error.URLError, TimeoutError, ConnectionError, EOFError):
                if attempt == len(waits):
                    raise
                wait = waits[attempt]
            finally:
                _last[0] = time.monotonic()
            sleep(wait)
