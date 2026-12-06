import asyncio
import base64
import json
import threading
import time

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.base import Chunk


PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/aX8AAAAASUVORK5CYII=')


class Capture:
    name = 'capture'

    def __init__(self):
        self.requests = []

    async def stream(self, request):
        self.requests.append(request)
        yield Chunk(type='text', text='ok')
        yield Chunk(type='done')


def test_file_references_and_images_reach_provider_and_untrusted_paths_rejected(tmp_path):
    provider = Capture()
    app = create_app(Settings(data_dir=tmp_path / 'data', provider='mock', serve_ui=False), provider=provider)
    with TestClient(app) as client:
        sid = client.post('/api/sessions', json={'title': 'attachments'}).json()['id']
        upload = client.post('/api/uploads', data={'kind': 'attachment'}, files={'file': ('笔记 space.txt', b'actual bytes sentinel', 'text/plain')})
        assert upload.status_code == 200
        ref = {'path': upload.json()['path'], 'name': '笔记 space.txt'}
        binary = client.post('/api/uploads', data={'kind': 'attachment'}, files={'file': ('笔记 space.txt', b'\xff\x00binary')}).json()['path']
        assert binary != ref['path']
        image = client.post('/api/uploads', files={'file': ('image.png', PNG, 'image/png')})
        assert image.status_code == 200
        response = client.post(f'/api/sessions/{sid}/messages', json={'text': 'read', 'attachments': [ref, {'path': binary, 'name': '笔记 space.txt'}], 'images': [image.json()['path']]})
        assert response.status_code == 200
        deadline = time.monotonic() + 5
        while not provider.requests and time.monotonic() < deadline:
            time.sleep(.01)
        assert provider.requests
        user = next(m for m in provider.requests[0].messages if m.role == 'user')
        text = user.content[0]['text']
        assert 'actual bytes sentinel' not in text
        assert base64.b64encode(b'\xff\x00binary').decode() not in text
        assert ref['path'] in text and binary in text
        assert text.count('[File reference] ') == 2
        assert text.count('\\u7b14\\u8bb0 space.txt') == 2
        assert base64.b64decode(user.content[1]['image_url']['url'].split(',')[1]) == PNG
        outside = tmp_path / 'outside.txt'
        outside.write_text('secret')
        denied = client.post(f'/api/sessions/{sid}/messages', json={'text': 'x', 'attachments': [{'path': str(outside), 'name': 'x'}]})
        assert denied.status_code == 400
        oversized = client.post('/api/uploads', data={'kind': 'attachment'}, files={'file': ('big', b'x' * 10_000_001)})
        assert oversized.status_code == 413
        # >2MB 但 <10MB 的上传仍走 /api/uploads 10MB 通道，不被 JSON 防护误伤。
        mid = client.post('/api/uploads', data={'kind': 'attachment'}, files={'file': ('mid', b'y' * 3_000_000)})
        assert mid.status_code == 200


def test_midrun_queued_image_provider_content(tmp_path):
    class ToolProvider(Capture):
        def __init__(self):
            super().__init__()
            self.release = threading.Event()

        async def stream(self, request):
            self.requests.append(request)
            if len(self.requests) == 1:
                while not self.release.is_set():
                    await asyncio.sleep(.01)
                yield Chunk(type='tool_call', tool_call={'index': 0, 'id': 'call1', 'type': 'function', 'function': {'name': 'read_file', 'arguments': json.dumps({'path': 'note.txt'})}})
            else:
                yield Chunk(type='text', text='ok')
            yield Chunk(type='done')

    (tmp_path / 'note.txt').write_text('tool data')
    provider = ToolProvider()
    app = create_app(Settings(data_dir=tmp_path / 'data', provider='mock', serve_ui=False), provider=provider)
    with TestClient(app) as client:
        sid = client.post('/api/sessions', json={'title': 'queue', 'workspace': str(tmp_path), 'mode': 'full'}).json()['id']
        image = client.post('/api/uploads', files={'file': ('image.png', PNG, 'image/png')}).json()['path']
        attachment = client.post('/api/uploads', data={'kind': 'attachment'}, files={'file': ('notes.txt', b'queued sentinel')}).json()['path']
        assert client.post(f'/api/sessions/{sid}/messages', json={'text': 'start'}).status_code == 200
        queued = client.post(f'/api/sessions/{sid}/messages', json={'text': 'queued bytes', 'images': [image], 'attachments': [{'path': attachment, 'name': 'notes.txt'}]})
        assert queued.status_code == 202
        provider.release.set()
        deadline = time.monotonic() + 5
        while len(provider.requests) < 2 and time.monotonic() < deadline:
            time.sleep(.01)
        assert len(provider.requests) >= 2
        messages = [m for m in provider.requests[1].messages if m.role == 'user' and isinstance(m.content, list)]
        assert len(messages) == 1
        assert 'queued bytes' in messages[0].content[0]['text']
        assert 'queued sentinel' not in messages[0].content[0]['text']
        assert attachment in messages[0].content[0]['text']
        assert base64.b64decode(messages[0].content[1]['image_url']['url'].split(',')[1]) == PNG


def test_attachment_kind_keeps_opaque_bytes_and_never_reencodes(tmp_path):
    from pathlib import Path

    app = create_app(Settings(data_dir=tmp_path / 'data', provider='mock', serve_ui=False))
    with TestClient(app) as client:
        response = client.post(
            '/api/uploads',
            data={'kind': 'attachment'},
            files={'file': ('actually_png.jpg', PNG, 'image/jpeg')},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload['mime'] == 'application/octet-stream'
        assert payload['path'].endswith('.bin')
        assert Path(payload['path']).read_bytes() == PNG


def test_uploaded_mismatched_name_reaches_provider_as_png(tmp_path):
    import io
    from PIL import Image

    provider = Capture()
    app = create_app(Settings(data_dir=tmp_path / 'data', provider='mock', serve_ui=False), provider=provider)
    with TestClient(app) as client:
        upload = client.post('/api/uploads', files={'file': ('screenshot.jpg', PNG, 'image/jpeg')})
        assert upload.status_code == 200, upload.text
        assert upload.json()['mime'] == 'image/png'
        assert upload.json()['path'].endswith('.png')
        sid = client.post('/api/sessions', json={'title': 'mismatch'}).json()['id']
        response = client.post(f'/api/sessions/{sid}/messages', json={'text': 'look', 'images': [upload.json()['path']]})
        assert response.status_code == 200
        deadline = time.monotonic() + 5
        while not provider.requests and time.monotonic() < deadline:
            time.sleep(.01)
        assert provider.requests
        # 末尾合成的 <context-reminder>（str）排在最后；带图片的是这条 user 消息。
        user_with_image = next(
            m for m in provider.requests[0].messages
            if m.role == 'user' and isinstance(m.content, list)
        )
        image_url = user_with_image.content[1]['image_url']['url']
        assert image_url.startswith('data:image/png;base64,')
        data = base64.b64decode(image_url.split(',', 1)[1])
        assert data.startswith(b'\x89PNG\r\n\x1a\n')
        with Image.open(io.BytesIO(data)) as image:
            assert image.format == 'PNG'
