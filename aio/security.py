"""Only a browser on this computer may use the page.

compose publishes the port on 127.0.0.1 only; this middleware also refuses any
request whose Host is not localhost (DNS rebinding) and any state-changing
request whose Origin is another site (CSRF)."""
from urllib.parse import urlsplit

LOCAL_HOSTS = {'localhost', '127.0.0.1', '[::1]', '::1'}
SAFE_METHODS = {'GET', 'HEAD', 'OPTIONS'}


def _hostname(value: str) -> str:
    value = value.strip().lower()
    if value.startswith('['):  # [::1]:8765
        return value.split(']')[0] + ']'
    return value.rsplit(':', 1)[0] if value.count(':') == 1 else value


def is_local_host(host: str) -> bool:
    return _hostname(host) in LOCAL_HOSTS


def is_local_origin(origin: str) -> bool:
    parts = urlsplit(origin.strip().lower())
    return parts.scheme in ('http', 'https') and is_local_host(parts.netloc)


class LocalOnly:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] in ('http', 'websocket'):
            headers = {k.decode('latin-1'): v.decode('latin-1') for k, v in scope['headers']}
            ok = is_local_host(headers.get('host', ''))
            if ok and (scope['type'] == 'websocket' or scope.get('method') not in SAFE_METHODS):
                origin = headers.get('origin')
                ok = origin is None or is_local_origin(origin)
            if not ok:
                if scope['type'] == 'websocket':
                    await send({'type': 'websocket.close', 'code': 1008})
                    return
                await send({'type': 'http.response.start', 'status': 403,
                            'headers': [(b'content-type', b'text/plain; charset=utf-8')]})
                await send({'type': 'http.response.body', 'body': b'Forbidden: local use only'})
                return
        await self.app(scope, receive, send)
