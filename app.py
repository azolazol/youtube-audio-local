"""A single-user, loopback-only audio download web app. Python 3.11+."""
from __future__ import annotations

import argparse
import collections
import http.server
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser

ROOT = Path(getattr(sys, '_MEIPASS', Path(__file__).parent))
DATA = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'ChariAudio'
WEB = ROOT / 'web'
VIDEO_ID = re.compile(r'^[A-Za-z0-9_-]{11}$')


def canonical_url(raw: str) -> str:
    if not isinstance(raw, str) or len(raw) > 2048:
        raise ValueError('유튜브 영상 주소를 입력해 주세요.')
    try:
        u = urllib.parse.urlsplit(raw.strip())
        if u.scheme != 'https' or u.username or u.password or u.port not in (None, 443):
            raise ValueError()
        host = (u.hostname or '').lower()
        if host == 'youtu.be':
            vid = u.path.strip('/')
        elif host in {'youtube.com', 'www.youtube.com', 'm.youtube.com', 'music.youtube.com'}:
            parts = u.path.strip('/').split('/')
            if u.path == '/watch':
                vid = urllib.parse.parse_qs(u.query).get('v', [''])[0]
            elif len(parts) == 2 and parts[0] in {'shorts', 'embed', 'live'}:
                vid = parts[1]
            else:
                raise ValueError()
        else:
            raise ValueError()
        if not VIDEO_ID.fullmatch(vid):
            raise ValueError()
    except (ValueError, TypeError):
        raise ValueError('https://로 시작하는 유튜브 영상 한 개의 주소를 입력해 주세요.') from None
    return f'https://www.youtube.com/watch?v={vid}'


def locate(name: str) -> str | None:
    suffix = '.exe' if os.name == 'nt' else ''
    for base in (DATA / 'bin', ROOT / 'bin'):
        p = base / (name + suffix)
        if p.is_file():
            return str(p)
    return shutil.which(name)


def stop_process(proc):
    if os.name == 'nt':
        subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'],
                       capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        proc.terminate()


class State:
    def __init__(self, data: Path = DATA):
        self.data = data
        self.lock = threading.RLock()
        self.jobs: dict[str, dict] = {}
        self.active: str | None = None
        self.process: subprocess.Popen | None = None
        self.token = secrets.token_urlsafe(32)

    def dependencies(self):
        return {name: bool(locate(name)) for name in ('yt-dlp', 'ffmpeg', 'ffprobe', 'deno')}

    def snapshot(self, job_id):
        with self.lock:
            j = self.jobs.get(job_id)
            return {k: v for k, v in j.items() if not k.startswith('_')} if j else None

    def start(self, url, fmt, confirmed):
        url = canonical_url(url)
        if confirmed is not True:
            raise ValueError('다운로드 권한과 이용약관 안내를 먼저 확인해 주세요.')
        if fmt not in ('mp3', 'm4a', 'best'):
            raise ValueError('지원하지 않는 오디오 형식입니다.')
        missing = [n for n, ok in self.dependencies().items() if not ok]
        if missing:
            raise ValueError('필수 도구가 없습니다. install.cmd를 실행해 주세요: ' + ', '.join(missing))
        with self.lock:
            if self.active:
                raise RuntimeError('진행 중인 다운로드를 완료하거나 취소해 주세요.')
            # A session retains at most five temporary results; audio never goes to GitHub.
            while len(self.jobs) >= 5:
                old = next(iter(self.jobs))
                shutil.rmtree(self.jobs.pop(old)['_dir'], ignore_errors=True)
            job_id = secrets.token_urlsafe(18)
            self.data.mkdir(parents=True, exist_ok=True)
            folder = Path(tempfile.mkdtemp(prefix='audio-', dir=self.data))
            self.jobs[job_id] = dict(id=job_id, status='starting', percent=None,
                                     message='영상 정보를 확인하고 있습니다.', filename=None,
                                     _dir=folder, _cancel=False)
            self.active = job_id
        threading.Thread(target=self.run, args=(job_id, url, fmt), daemon=True).start()
        return job_id

    def update(self, job_id, **values):
        with self.lock:
            self.jobs[job_id].update(values)

    def run(self, job_id, url, fmt):
        folder = self.jobs[job_id]['_dir']
        tail = collections.deque(maxlen=8)
        args = [locate('yt-dlp'), '--ignore-config', '--no-plugin-dirs', '--no-playlist',
                '--no-cookies', '--no-cookies-from-browser', '--no-cache-dir', '--no-colors',
                '--encoding', 'utf-8', '--no-simulate', '--newline', '--progress',
                '--no-overwrites', '--socket-timeout', '20', '--retries', '2',
                '--max-filesize', '500M', '--match-filter', '!is_live & duration <= 14400',
                '--ffmpeg-location', str(Path(locate('ffmpeg')).parent),
                '--js-runtimes', 'deno:' + locate('deno'),
                '-f', 'bestaudio/best', '-x', '--audio-format', fmt,
                '--audio-quality', '0', '--windows-filenames', '--trim-filenames', '160',
                '-o', str(folder / '%(title).120B [%(id)s].%(ext)s'),
                '--progress-template', 'download:CHARI_PROGRESS:%(progress._percent_str)s',
                '--print', 'after_move:CHARI_FILE:%(filepath)s', '--', url]
        started = time.monotonic()
        try:
            flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
            with self.lock:
                if self.jobs[job_id]['_cancel']:
                    raise InterruptedError()
                proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        text=True, encoding='utf-8', errors='replace',
                                        creationflags=flags, stdin=subprocess.DEVNULL)
                self.process = proc
            self.update(job_id, status='downloading', message='오디오를 내려받고 있습니다.')
            timer = threading.Timer(1800, stop_process, args=(proc,))
            timer.daemon = True
            timer.start()
            try:
                for line in proc.stdout:
                    line = line.strip()
                    if line.startswith('CHARI_PROGRESS:'):
                        match = re.search(r'(\d+(?:\.\d+)?)%', line)
                        if match:
                            pct = min(99, float(match[1]))
                            self.update(job_id, percent=pct,
                                        message='오디오 형식을 변환하고 있습니다.' if pct >= 99 else '오디오를 내려받고 있습니다.')
                    elif line.startswith('CHARI_FILE:'):
                        p = Path(line.removeprefix('CHARI_FILE:')).resolve()
                        if p.parent == folder.resolve() and p.is_file():
                            self.update(job_id, _file=p, filename=p.name)
                    elif line:
                        tail.append(line)
                code = proc.wait()
            finally:
                timer.cancel()
            if self.jobs[job_id]['_cancel']:
                raise InterruptedError()
            if code or not self.jobs[job_id].get('_file'):
                raise RuntimeError(' / '.join(tail))
            self.update(job_id, status='complete', percent=100,
                        message='준비됐습니다. 아래 버튼을 눌러 컴퓨터에 저장하세요.')
        except InterruptedError:
            self.update(job_id, status='cancelled', message='다운로드를 취소했습니다.')
        except Exception as exc:
            detail = str(exc)
            lower = detail.lower()
            if time.monotonic() - started >= 1790:
                message = '처리 시간이 30분을 초과했습니다. 더 짧은 영상으로 시도해 주세요.'
            elif any(s in lower for s in ('private', 'sign in', 'members-only', 'premium', 'drm', 'age-restricted')):
                message = '공개적으로 접근할 수 없는 영상입니다. 로그인·유료 콘텐츠·DRM 우회는 지원하지 않습니다.'
            elif any(s in lower for s in ('duration', 'filter', 'live')):
                message = '실시간 방송 또는 4시간을 넘는 영상은 지원하지 않습니다.'
            else:
                message = '다운로드에 실패했습니다. 주소와 네트워크를 확인하고, update.cmd로 도구를 업데이트해 주세요.'
            self.update(job_id, status='error', message=message)
            # Details are local only; no telemetry or history service.
            print('Download failed:', detail[-1600:], file=sys.stderr)
        finally:
            with self.lock:
                self.process = None
                self.active = None
            if self.jobs[job_id]['status'] != 'complete':
                shutil.rmtree(folder, ignore_errors=True)

    def cancel(self, job_id):
        with self.lock:
            if self.active != job_id:
                raise ValueError('진행 중인 작업이 아닙니다.')
            self.jobs[job_id]['_cancel'] = True
            if self.process:
                stop_process(self.process)

    def clean(self):
        with self.lock:
            if self.active:
                self.cancel(self.active)
            for job in self.jobs.values():
                shutil.rmtree(job['_dir'], ignore_errors=True)


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = 'ChariAudio/1.0'

    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def log_message(self, *_):
        pass

    @property
    def state(self):
        return self.server.state

    def trusted_host(self):
        return self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}'

    def headers_for(self, status, kind, length=None):
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if length is not None:
            self.send_header('Content-Length', str(length))

    def json_reply(self, status, value):
        b = json.dumps(value, ensure_ascii=False).encode()
        self.headers_for(status, 'application/json; charset=utf-8', len(b))
        self.end_headers()
        self.wfile.write(b)

    def authorized(self):
        return secrets.compare_digest(self.headers.get('X-Session-Token', ''), self.state.token)

    def do_GET(self):
        if not self.trusted_host():
            return self.json_reply(403, {'error': '허용되지 않은 호스트입니다.'})
        u = urllib.parse.urlsplit(self.path)
        if u.path in ('/', '/style.css', '/app.js'):
            names = {'/': ('index.html', 'text/html; charset=utf-8'),
                     '/style.css': ('style.css', 'text/css; charset=utf-8'),
                     '/app.js': ('app.js', 'text/javascript; charset=utf-8')}
            name, kind = names[u.path]
            b = (WEB / name).read_bytes().replace(b'__SESSION_TOKEN__', self.state.token.encode())
            self.headers_for(200, kind, len(b))
            self.end_headers()
            return self.wfile.write(b)
        if u.path.startswith('/file/'):
            # Token in this download URL is held in memory and never written to access logs.
            token = urllib.parse.parse_qs(u.query).get('token', [''])[0]
            if not secrets.compare_digest(token, self.state.token):
                return self.json_reply(403, {'error': '인증이 필요합니다.'})
            job_id = u.path.removeprefix('/file/')
            with self.state.lock:
                job = self.state.jobs.get(job_id)
                if not job or job['status'] != 'complete':
                    return self.json_reply(404, {'error': '파일을 찾을 수 없습니다.'})
                try:
                    f = job['_file'].open('rb')
                except OSError:
                    return self.json_reply(404, {'error': '파일을 다시 준비해 주세요.'})
                size = os.fstat(f.fileno()).st_size
                filename = job['filename']
            self.headers_for(200, 'application/octet-stream', size)
            self.send_header('Content-Disposition', "attachment; filename=audio; filename*=UTF-8''" + urllib.parse.quote(filename))
            self.end_headers()
            try:
                with f:
                    shutil.copyfileobj(f, self.wfile)
            except (BrokenPipeError, ConnectionResetError):
                pass
            return
        if not self.authorized():
            return self.json_reply(403, {'error': '인증이 필요합니다.'})
        if u.path == '/api/status':
            return self.json_reply(200, {'dependencies': self.state.dependencies()})
        if u.path.startswith('/api/jobs/'):
            job = self.state.snapshot(u.path.removeprefix('/api/jobs/'))
            return self.json_reply(200 if job else 404, job or {'error': '작업이 없습니다.'})
        self.json_reply(404, {'error': '찾을 수 없습니다.'})

    def do_POST(self):
        expected_origin = f'http://127.0.0.1:{self.server.server_port}'
        if not self.trusted_host() or self.headers.get('Origin') != expected_origin or not self.authorized():
            return self.json_reply(403, {'error': '이 컴퓨터의 앱 화면에서 다시 시도해 주세요.'})
        if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
            return self.json_reply(415, {'error': 'JSON 요청만 지원합니다.'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 4096:
                raise ValueError('요청이 너무 크거나 비어 있습니다.')
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError('잘못된 요청입니다.')
            if self.path == '/api/jobs':
                job = self.state.start(body.get('url'), body.get('format'), body.get('confirmed'))
                return self.json_reply(202, {'id': job})
            if self.path.startswith('/api/cancel/'):
                self.state.cancel(self.path.removeprefix('/api/cancel/'))
                return self.json_reply(200, {'ok': True})
            return self.json_reply(404, {'error': '찾을 수 없습니다.'})
        except (ValueError, TypeError, UnicodeError) as exc:
            self.json_reply(400, {'error': str(exc)})
        except RuntimeError as exc:
            self.json_reply(409, {'error': str(exc)})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--update-tools', action='store_true')
    args = parser.parse_args()
    if os.name == 'nt' and (args.update_tools or not all(State().dependencies().values())):
        from tools import install
        try:
            install(force=args.update_tools)
        except Exception as exc:
            print(f'Setup failed: {exc}\nTry install.cmd again.', file=sys.stderr)
            if getattr(sys, 'frozen', False):
                input('Press Enter to close...')
            raise SystemExit(1)
        if args.update_tools:
            return
    server = http.server.ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    server.daemon_threads = True
    server.state = State()
    url = f'http://127.0.0.1:{server.server_port}'
    print(f'Chari Audio: {url}\nKeep this window open. Ctrl+C to stop.')
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.state.clean()
        server.server_close()


if __name__ == '__main__':
    main()
