"""Install Windows x64 dependencies from their official GitHub releases."""
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import tempfile
import urllib.request
import zipfile

TARGET = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'ChariAudio' / 'bin'
RELEASES = [
    ('yt-dlp/yt-dlp', 'latest', 'yt-dlp.exe', ['yt-dlp.exe']),
    ('yt-dlp/FFmpeg-Builds', 'tags/latest', 'ffmpeg-master-latest-win64-gpl.zip', ['ffmpeg.exe', 'ffprobe.exe']),
    ('denoland/deno', 'latest', 'deno-x86_64-pc-windows-msvc.zip', ['deno.exe']),
]


def request(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={
        'User-Agent': 'ChariAudio-Installer/1.0', 'Accept': 'application/vnd.github+json'
    }), timeout=60)


def download_asset(repo, release, asset_name, folder):
    with request(f'https://api.github.com/repos/{repo}/releases/{release}') as response:
        data = json.load(response)
    asset = next((a for a in data['assets'] if a['name'] == asset_name), None)
    if not asset:
        raise RuntimeError(f'Official release file missing: {repo}/{asset_name}')
    digest = asset.get('digest') or ''
    if not re.fullmatch(r'sha256:[0-9a-fA-F]{64}', digest):
        raise RuntimeError(f'Official SHA-256 digest unavailable for {asset_name}; installation stopped.')
    url = asset['browser_download_url']
    if not url.startswith(f'https://github.com/{repo}/releases/download/'):
        raise RuntimeError('Unexpected download URL')
    destination = folder / asset_name
    sha = hashlib.sha256()
    count = 0
    print(f'Downloading {repo}: {asset_name}', flush=True)
    with request(url) as response, destination.open('wb') as output:
        while block := response.read(1024 * 1024):
            count += len(block)
            if count > 400 * 1024 * 1024:
                raise RuntimeError('Unexpectedly large download')
            sha.update(block)
            output.write(block)
    if count != asset['size'] or sha.hexdigest().lower() != digest[7:].lower():
        raise RuntimeError(f'Download integrity check failed: {asset_name}')
    return destination, data['tag_name']


def install(force=False):
    if os.name != 'nt' or platform.machine().lower() not in ('amd64', 'x86_64'):
        raise RuntimeError('The automatic installer supports Windows x64 only.')
    TARGET.mkdir(parents=True, exist_ok=True)
    versions = {}
    for repo, release, asset, names in RELEASES:
        if not force and all((TARGET / name).is_file() for name in names):
            continue
        with tempfile.TemporaryDirectory(prefix='chari-install-') as tmp:
            folder = Path(tmp)
            path, version = download_asset(repo, release, asset, folder)
            staged = {}
            if path.suffix == '.zip':
                with zipfile.ZipFile(path) as archive:
                    for name in names:
                        matches = [m for m in archive.infolist() if m.filename.split('/')[-1] == name]
                        if len(matches) != 1:
                            raise RuntimeError('Missing or ambiguous binary: ' + name)
                        if matches[0].file_size > 300 * 1024 * 1024:
                            raise RuntimeError('Unexpectedly large binary')
                        out = folder / name
                        with archive.open(matches[0]) as src, out.open('wb') as dst:
                            shutil.copyfileobj(src, dst)
                        staged[name] = out
            else:
                staged[names[0]] = path
            for name, source in staged.items():
                new = TARGET / (name + '.new')
                shutil.copy2(source, new)
                os.replace(new, TARGET / name)
            versions[repo] = version
    if versions:
        (TARGET / 'last-update.json').write_text(json.dumps(versions, indent=2), encoding='utf-8')
    print('Ready. Run start.cmd (or ChariAudio.exe).', flush=True)


if __name__ == '__main__':
    import sys
    try:
        install(force='--update' in sys.argv)
    except Exception as exc:
        print(f'Installation failed: {exc}', file=sys.stderr)
        raise SystemExit(1)
