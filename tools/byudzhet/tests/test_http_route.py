import errno
import ssl

import httpx
import pytest

from ingest.http import Client, Failed


@pytest.mark.parametrize('recover,cert_error,attempts', [(True, False, 2), (False, False, 4), (False, True, 1)])
def test_retry_only_a_failed_route(recover, cert_error, attempts):
    calls, delays = [], []
    def fetch(request):
        calls.append(request)
        if recover and len(calls) == 2:
            return httpx.Response(200, content=b'ok')
        try:
            if cert_error:
                raise ssl.SSLCertVerificationError('bad certificate')
            raise OSError(errno.EHOSTUNREACH, 'No route to host')
        except OSError as cause:
            raise httpx.ConnectError(str(cause)) from cause

    client = Client(transport=httpx.MockTransport(fetch), pause=0, sleep=delays.append)
    try:
        if recover:
            assert client.get('https://example.test/') == b'ok'
        else:
            with pytest.raises(Failed):
                client.get('https://example.test/')
    finally:
        client.close()
    assert len(calls) == attempts
    assert [s for s in delays if s > 0] == [30, 120, 600][:attempts-1]
