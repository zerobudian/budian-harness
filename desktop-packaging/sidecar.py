"""Private desktop entry point; bundled with PyInstaller, never imports user code."""
import asyncio
import html
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import sys
import threading

import uvicorn
from budian_harness.app import create_app
from budian_harness.config import Settings


def main():
    # EOF means the owning desktop has exited, even if PyInstaller's one-file
    # supervisor was terminated. No process lookup or PID-based killing.
    def watch_parent():
        while sys.stdin.buffer.read(1):
            pass
        os._exit(0)
    threading.Thread(target=watch_parent, daemon=True).start()

    token = secrets.token_urlsafe(32)
    bootstrap = secrets.token_urlsafe(32)
    os.environ.pop('BUDIAN_ALLOWED_HOSTS', None)
    settings = Settings()
    # Do not run the desktop and a separately started web server against the
    # same SQLite database unless the user explicitly opts in.
    if not os.getenv('BUDIAN_DATA_DIR'):
        settings.data_dir = Path.home() / '.budian-harness-desktop'
    settings.host = "127.0.0.1"
    # Desktop users configure providers through the UI; start the router now so
    # saving a key does not leave this process on the offline mock provider.
    settings.provider = "router"
    settings.api_token = token
    settings.serve_ui = True
    settings.ui_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1])) / "dist"
    settings.ensure_dirs()
    app = create_app(settings)
    # A stable origin is required for WebView localStorage to survive restarts.
    # An occupied port is a hard startup failure: never attach to its owner.
    port = int(os.getenv('BUDIAN_DESKTOP_PORT', '49293'))
    if port <= 0 or port > 65535 or port == 8787:
        raise ValueError('invalid desktop port')
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", port))
    sock.listen(128)
    used = False

    async def desktop_app(scope, receive, send):
        nonlocal used
        if scope['type'] == 'http' and scope['path'] == '/desktop-bootstrap/' + bootstrap:
            headers = dict(scope['headers'])
            expected = f'127.0.0.1:{port}'.encode()
            if used or scope['method'] != 'GET' or headers.get(b'host') != expected or headers.get(b'origin') not in (None, b'http://' + expected):
                await send({'type': 'http.response.start', 'status': 403, 'headers': []})
                await send({'type': 'http.response.body', 'body': b'Forbidden'})
                return
            used = True
            body = ('<!doctype html><meta charset="utf-8"><title>Starting</title>'
                    '<form method="post" action="/auth/login"><input name="token" value="'
                    + html.escape(token, quote=True) + '"></form>'
                    '<script>document.forms[0].submit()</script>').encode()
            await send({'type': 'http.response.start', 'status': 200, 'headers': [
                (b'content-type', b'text/html; charset=utf-8'),
                (b'cache-control', b'no-store'), (b'referrer-policy', b'no-referrer'),
                (b'content-security-policy', b"default-src 'none'; script-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"),
                (b'x-content-type-options', b'nosniff')]})
            await send({'type': 'http.response.body', 'body': body})
            return
        await app(scope, receive, send)

    async def serve():
        server = uvicorn.Server(uvicorn.Config(desktop_app, host='127.0.0.1', port=port, log_level='warning', access_log=False))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        while not server.started:
            if task.done():
                await task
                raise RuntimeError('backend failed before readiness')
            await asyncio.sleep(0.05)
        def health_check():
            conn = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
            try:
                conn.request('GET', '/api/health')
                response = conn.getresponse()
                response.read()
                if response.status != 200:
                    raise RuntimeError('backend health check failed')
            finally:
                conn.close()
        await asyncio.to_thread(health_check)
        print(json.dumps({'port': port, 'bootstrap': bootstrap}), flush=True)
        await task

    asyncio.run(serve())


if __name__ == '__main__':
    main()
