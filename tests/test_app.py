import hashlib
import http.client
import http.server
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import app
import tools


class URLTests(unittest.TestCase):
    def test_youtube_variants_canonicalize_to_one_video(self):
        expected = 'https://www.youtube.com/watch?v=dQw4w9WgXcQ'
        for url in ['https://youtu.be/dQw4w9WgXcQ?si=tracking',
                    'https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=playlist',
                    'https://m.youtube.com/shorts/dQw4w9WgXcQ',
                    'https://music.youtube.com/watch?v=dQw4w9WgXcQ',
                    'https://www.youtube.com/live/dQw4w9WgXcQ']:
            with self.subTest(url=url):
                self.assertEqual(app.canonical_url(url), expected)

    def test_rejects_untrusted_urls_and_non_video_inputs(self):
        for url in ['http://youtu.be/dQw4w9WgXcQ', 'https://youtube.com.evil.test/watch?v=dQw4w9WgXcQ',
                    'https://youtube.com@evil.test/watch?v=dQw4w9WgXcQ',
                    'https://evil.test@youtube.com/watch?v=dQw4w9WgXcQ',
                    'https://youtube.com:123/watch?v=dQw4w9WgXcQ',
                    'https://youtube.com/playlist?list=PL123', 'file:///etc/passwd',
                    'https://127.0.0.1/', '--exec calc', None, [],
                    'https://youtu.be/../../test', 'https://youtu.be/not-video']:
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    app.canonical_url(url)


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), app.Handler)
        self.server.daemon_threads = True
        self.state = self.server.state = app.State(Path(self.tmp.name))
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.state.clean()
        self.tmp.cleanup()

    def request(self, path='/', method='GET', body=None, headers=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        h = {'X-Session-Token': self.state.token,
             'Origin': f'http://127.0.0.1:{self.port}', 'Content-Type': 'application/json'}
        if headers:
            h.update(headers)
        c.request(method, path, body=json.dumps(body) if body is not None else None, headers=h)
        r = c.getresponse()
        result = r.status, dict(r.getheaders()), r.read()
        c.close()
        return result

    def test_page_token_and_security_headers(self):
        status, headers, body = self.request()
        self.assertEqual(status, 200)
        self.assertIn(self.state.token.encode(), body)
        self.assertNotIn(b'__SESSION_TOKEN__', body)
        self.assertIn("frame-ancestors 'none'", headers['Content-Security-Policy'])
        self.assertNotIn('Access-Control-Allow-Origin', headers)

    def test_blocks_dns_rebinding_and_foreign_origin(self):
        self.assertEqual(self.request(headers={'Host': 'evil.test'})[0], 403)
        self.assertEqual(self.request('/api/jobs', 'POST', {}, {'Origin': 'https://evil.test'})[0], 403)
        self.assertEqual(self.request('/api/jobs', 'POST', {}, {'X-Session-Token': 'bad'})[0], 403)
        self.assertEqual(self.request('/api/status', headers={'X-Session-Token': ''})[0], 403)

    def test_invalid_request_and_missing_consent(self):
        self.assertEqual(self.request('/api/jobs', 'POST', [1, 2])[0], 400)
        self.assertEqual(self.request('/api/jobs', 'POST', {'url': 'https://youtu.be/dQw4w9WgXcQ',
                                                         'format': 'mp3', 'confirmed': False})[0], 400)
        self.assertEqual(self.request('/api/jobs', 'POST', {}, {'Content-Type': 'text/plain'})[0], 415)

    def test_async_job_file_and_browser_download(self):
        def fake_run(job_id, url, fmt):
            folder = self.state.jobs[job_id]['_dir']
            path = folder / '한글 테스트.mp3'
            path.write_bytes(b'ID3-test-audio')
            self.state.update(job_id, status='complete', percent=100, filename=path.name, _file=path)
            self.state.active = None
        with patch.object(self.state, 'dependencies', return_value={'yt-dlp': True}), \
             patch.object(self.state, 'run', side_effect=fake_run):
            status, _, body = self.request('/api/jobs', 'POST', {
                'url': 'https://youtu.be/dQw4w9WgXcQ', 'format': 'mp3', 'confirmed': True})
            self.assertEqual(status, 202)
            job_id = json.loads(body)['id']
            # Poll the real HTTP API; never download a third party's copyrighted audio in tests.
            for _ in range(100):
                _, _, body = self.request('/api/jobs/' + job_id)
                result = json.loads(body)
                if result['status'] == 'complete':
                    break
            self.assertEqual(result['status'], 'complete')
            self.assertNotIn('_file', result)
            self.assertNotIn('_dir', result)
            self.assertEqual(self.request('/file/' + job_id)[0], 403)
            status, headers, body = self.request('/file/' + job_id + '?token=' + self.state.token)
            self.assertEqual(status, 200)
            self.assertEqual(body, b'ID3-test-audio')
            self.assertIn("filename*=UTF-8''", headers['Content-Disposition'])


class WorkerTests(unittest.TestCase):
    def test_progress_output_final_path_and_safe_subprocess_arguments(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = app.State(Path(tmp))
            folder = Path(tmp) / 'job'
            folder.mkdir()
            output = folder / 'test.mp3'
            output.write_bytes(b'ID3')
            state.jobs['id'] = {'_dir': folder, '_cancel': False, 'status': 'starting'}
            state.active = 'id'
            process = unittest.mock.Mock()
            process.stdout = io.StringIO(f'CHARI_PROGRESS:50.0%\nCHARI_FILE:{output}\n')
            process.wait.return_value = 0
            with patch('app.locate', side_effect=lambda name: '/bin/' + name), \
                 patch('app.subprocess.Popen', return_value=process) as popen:
                state.run('id', 'https://www.youtube.com/watch?v=dQw4w9WgXcQ', 'mp3')
            args = popen.call_args.args[0]
            self.assertIn('--no-playlist', args)
            self.assertIn('--ignore-config', args)
            self.assertIn('--no-plugin-dirs', args)
            self.assertIn('--no-cookies', args)
            self.assertEqual(args[-2], '--')
            self.assertNotIn('shell', popen.call_args.kwargs)
            self.assertEqual(state.snapshot('id')['status'], 'complete')
            self.assertIsNone(state.active)

    def test_cancel_before_spawn_does_not_run_downloader(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = app.State(Path(tmp))
            state.jobs['id'] = {'_dir': Path(tmp), '_cancel': True, 'status': 'starting'}
            state.active = 'id'
            with patch('app.locate', side_effect=lambda name: '/bin/' + name), \
                 patch('app.subprocess.Popen') as popen:
                state.run('id', 'https://www.youtube.com/watch?v=dQw4w9WgXcQ', 'mp3')
            popen.assert_not_called()
            self.assertEqual(state.snapshot('id')['status'], 'cancelled')


class InstallTests(unittest.TestCase):
    def test_release_integrity_accepts_only_correct_hash_and_size(self):
        payload = b'official executable test bytes'
        asset = {'name': 'test.exe', 'digest': 'sha256:' + hashlib.sha256(payload).hexdigest(),
                 'size': len(payload), 'browser_download_url': 'https://github.com/owner/repo/releases/download/v1/test.exe'}
        for digest, size, should_pass in [(asset['digest'], len(payload), True),
                                          ('sha256:' + '0' * 64, len(payload), False),
                                          ('', len(payload), False),
                                          (asset['digest'], 1, False)]:
            with self.subTest(digest=digest, size=size), tempfile.TemporaryDirectory() as tmp:
                info = dict(asset, digest=digest, size=size)
                responses = [io.BytesIO(json.dumps({'assets': [info], 'tag_name': 'v1'}).encode()),
                             io.BytesIO(payload)]
                with patch('tools.request', side_effect=responses):
                    if should_pass:
                        path, _ = tools.download_asset('owner/repo', 'latest', 'test.exe', Path(tmp))
                        self.assertEqual(path.read_bytes(), payload)
                    else:
                        with self.assertRaises(RuntimeError):
                            tools.download_asset('owner/repo', 'latest', 'test.exe', Path(tmp))


if __name__ == '__main__':
    unittest.main()
