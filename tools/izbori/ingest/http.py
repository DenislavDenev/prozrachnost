"""The manners towards results.cik.bg: one request at a time, PAUSE between them, Retry-After on 429 and 5xx. A refusal
(403, also a bot check) is final: nothing is done to get around it. Certificates are always checked."""
import time
import urllib.error
import urllib.parse
import urllib.request

from .config import PAUSE, USER_AGENT


class Refused(Exception):
    """The source answered 403, 404 or 410: reported, not retried."""


_last = [0.0]


def fetch(url, data=None, timeout=600, retries=4, delay=30):
    """GET, or a form POST when `data` is a dict. Returns the bytes of the answer."""
    body = None if data is None else urllib.parse.urlencode(data).encode()
    headers = {'User-Agent': USER_AGENT, 'Accept': '*/*'}
    for attempt in range(retries):
        time.sleep(max(0.0, _last[0] + PAUSE - time.monotonic()))
        try:
            with urllib.request.urlopen(urllib.request.Request(url, body, headers), timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 404, 410):
                raise Refused(f'{e.code} {url}') from e
            if e.code != 429 and e.code < 500:
                raise
            retry = e.headers.get('Retry-After') if e.headers else None
            wait = int(retry) if retry and retry.isdigit() else delay
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            wait = delay
        finally:
            _last[0] = time.monotonic()
        if attempt < retries - 1:
            time.sleep(min(wait, 600))
            delay = min(delay * 2, 600)
    raise RuntimeError(f'{url}: няма отговор след {retries} опита')
