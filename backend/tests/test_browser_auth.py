import base64

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
import pytest

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers import MockProvider


def test_browser_session_authenticates_rest_upload_files_and_websocket(tmp_path):
    settings = Settings(data_dir=tmp_path, provider='mock', api_token='test-secret', serve_ui=False)
    with TestClient(create_app(settings, provider=MockProvider())) as client:
        origin = {'Origin': 'http://testserver'}
        assert client.get('/api/models').status_code == 401
        assert client.post('/auth/login', data={'token': 'bad'}, headers=origin).status_code == 401
        assert client.post('/auth/login', data={'token': 'test-secret'}, headers={'Origin': 'http://evil.test'}).status_code == 403
        response = client.post('/auth/login', data={'token': 'test-secret'}, headers=origin, follow_redirects=False)
        assert response.status_code == 303
        assert 'HttpOnly' in response.headers['set-cookie'] and 'SameSite=strict' in response.headers['set-cookie']
        assert 'test-secret' not in response.headers['set-cookie']
        assert client.get('/api/models').status_code == 200
        assert client.get('/api/providers').status_code == 200
        assert client.post('/api/sessions', json={}, headers={'Origin': 'http://evil.test'}).status_code == 403
        assert client.post('/api/sessions', json={}).status_code == 403
        sid = client.post('/api/sessions', json={}, headers=origin).json()['id']
        image = base64.b64decode(
            'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='
        )
        upload = client.post('/api/uploads', files={'file': ('test.png', image, 'image/png')}, headers=origin)
        assert upload.status_code == 200
        assert client.get('/api/files', params={'path': upload.json()['path']}).content == image
        with client.websocket_connect(f'/ws/sessions/{sid}', headers=origin) as socket:
            socket.send_json({'type': 'ping'})
            while socket.receive_json().get('type') != 'pong':
                pass
        with client.websocket_connect(f'/ws/sessions/{sid}', headers={'Origin': 'http://evil.test'}) as socket:
            with pytest.raises(WebSocketDisconnect) as excinfo:
                socket.receive_json()
            assert excinfo.value.code == 4401


def test_bearer_still_works_and_query_token_is_rejected(tmp_path):
    settings = Settings(data_dir=tmp_path, provider='mock', api_token='test-secret', serve_ui=False)
    with TestClient(create_app(settings, provider=MockProvider())) as client:
        headers = {'Authorization': 'Bearer test-secret'}
        sid = client.post('/api/sessions', json={}, headers=headers).json()['id']
        with client.websocket_connect(f'/ws/sessions/{sid}?token=test-secret') as socket:
            with pytest.raises(WebSocketDisconnect) as excinfo:
                socket.receive_json()
            assert excinfo.value.code == 4401
        with client.websocket_connect(f'/ws/sessions/{sid}', headers=headers) as socket:
            socket.send_json({'type': 'ping'})
            while socket.receive_json().get('type') != 'pong':
                pass
