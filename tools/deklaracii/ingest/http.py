"""One connection to the register: one request at a time, at least PAUSE between two, Retry-After on 429 and 5xx,
a refusal (403, 404, 405, 410) is not retried. Certificates are always checked."""
import hashlib
import http.client
import ssl
import time
import urllib.parse

from .config import INTERMEDIATE, INTERMEDIATE_SHA256, PAUSE, USER_AGENT


class Refused(Exception):
    """The source answered 403, 404, 405 or 410: reported, not retried."""


class Unreachable(Exception):
    """No usable answer after the retries. The step stops: the source is down or refuses us."""


def context(cafile=None):
    """The system's roots plus the pinned intermediate. The intermediate is never a trust anchor on its own:
    VERIFY_X509_PARTIAL_CHAIN (on by default from Python 3.13) is cleared, so the chain must reach a root."""
    pem = INTERMEDIATE.read_text(encoding='ascii')
    found = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()
    if found != INTERMEDIATE_SHA256:
        raise RuntimeError(f'междинният сертификат не е закованият: {found}')
    ctx = ssl.create_default_context(cafile=cafile)
    ctx.load_verify_locations(cadata=pem)
    ctx.verify_flags &= ~getattr(ssl, 'VERIFY_X509_PARTIAL_CHAIN', 0)
    return ctx


class Client:
    def __init__(self, delays=(30, 120, 600), pause=PAUSE, sleep=time.sleep):
        self.delays, self.pause, self.sleep = delays, pause, sleep
        self._conn = self._host = self._ctx = None
        self._last = 0.0

    def _connection(self, host):
        if self._conn is None or self._host != host:
            self.close()
            self._ctx = self._ctx or context()
            self._conn, self._host = http.client.HTTPSConnection(host, timeout=120, context=self._ctx), host
        return self._conn

    def close(self):
        if self._conn:
            self._conn.close()
        self._conn = None

    def _request(self, url):
        parts = urllib.parse.urlsplit(url)
        conn = self._connection(parts.netloc)
        conn.request('GET', parts.path, headers={'User-Agent': USER_AGENT, 'Accept': '*/*'})
        answer = conn.getresponse()
        return answer.status, answer.getheader('Retry-After'), answer.read()

    def get(self, url):
        error = None
        for delay in (0, *self.delays):
            if delay:
                self.sleep(delay)
            self.sleep(max(0.0, self._last + self.pause - time.monotonic()))
            try:
                status, retry, body = self._request(url)
            except ssl.SSLError:
                raise   # a certificate that does not check is never worked around
            except (OSError, http.client.HTTPException) as e:
                error, delay_hint = e, None
                self.close()
                continue
            finally:
                self._last = time.monotonic()
            if status == 200:
                return body
            if status in (403, 404, 405, 410):
                raise Refused(f'{status} {url}')
            error = f'HTTP {status}'
            if status != 429 and status < 500:
                break
            if retry and retry.isdigit():
                self.sleep(min(int(retry), 600))
        raise Unreachable(f'{url}: {error}')
