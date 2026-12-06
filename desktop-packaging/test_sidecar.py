"""Isolated source-sidecar smoke test. Never touches the user's data or port 8787."""
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]

class DesktopSidecarTest(unittest.TestCase):
    def test_lifecycle_and_browser_security(self):
        with tempfile.TemporaryDirectory() as data:
            env = {'PATH': os.defpath, 'HOME': data, 'USERPROFILE': data,
                   'PYTHONPATH': str(ROOT / 'backend'), 'BUDIAN_DATA_DIR': data}
            p = subprocess.Popen([sys.executable, '-u', str(ROOT / 'desktop-packaging/sidecar.py')],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
            try:
                line = p.stdout.readline()
                self.assertTrue(line, 'sidecar failed before readiness')
                ready = json.loads(line)
                port = ready['port']
                self.assertNotEqual(port, 8787)
                host = f'127.0.0.1:{port}'
                def request(method, path, body=None, headers=None):
                    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
                    try:
                        conn.request(method, path, body=body, headers=headers or {})
                        response = conn.getresponse()
                        return response.status, dict(response.getheaders()), response.read()
                    finally:
                        conn.close()
                path = '/desktop-bootstrap/' + ready['bootstrap']
                self.assertEqual(request('GET', path, headers={'Host': 'evil.example'})[0], 403)
                self.assertEqual(request('GET', path, headers={'Origin': 'https://evil.example'})[0], 403)
                self.assertEqual(request('GET', '/api/sessions')[0], 401)
                status, _, body = request('GET', path)
                self.assertEqual(status, 200)
                self.assertEqual(request('GET', path)[0], 403)
                token = re.search(b'name="token" value="([^"]+)"', body).group(1).decode()
                form = urlencode({'token': token})
                headers = {'Content-Type': 'application/x-www-form-urlencoded', 'Origin': 'http://' + host}
                status, headers, _ = request('POST', '/auth/login', form, headers)
                self.assertEqual(status, 303)
                cookie = headers['set-cookie'].split(';', 1)[0]
                self.assertEqual(request('GET', '/', headers={'Cookie': cookie})[0], 200)
                health_status, _, health_body = request('GET', '/api/health')
                self.assertEqual(health_status, 200)
                self.assertEqual(json.loads(health_body)['provider'], 'router')
                self.assertEqual(request('GET', '/api/health', headers={'Host': 'evil.example'})[0], 403)
                self.assertEqual(request('GET', '/api/health', headers={'Origin': 'https://evil.example'})[0], 403)
            finally:
                p.stdin.close()
                try:
                    p.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
                    self.fail('sidecar did not exit on parent EOF')
                p.stdout.close()
                p.stderr.close()

if __name__ == '__main__':
    unittest.main()
