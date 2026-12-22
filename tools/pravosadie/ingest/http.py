"""One connection's manners: one request at a time, PAUSE between them, Retry-After on 429 and 5xx, a refusal (403) is
not retried. Certificates are always checked. The prosecution's API answers only a request that says what it accepts
and in which language."""
import time
import urllib.error
import urllib.request

from .config import PAUSE, USER_AGENT


class Refused(Exception):
    """The source answered 403, 404 or 410: reported, not retried."""


_last = [0.0]


def fetch(url, timeout=120, retries=4, delay=30):
    headers = {'User-Agent': USER_AGENT, 'Accept': 'application/json, text/plain, */*', 'Accept-Language': 'bg'}
    for attempt in range(retries):
        time.sleep(max(0.0, _last[0] + PAUSE - time.monotonic()))
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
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
