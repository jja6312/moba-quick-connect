"""User-requested stable releases from this application's public repository.

No credentials or connection data are sent. Both downloads are pinned to the
asset digests supplied by the HTTPS GitHub release API before installation.
"""
from dataclasses import dataclass
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

import core

REPOSITORY = 'jja6312/moba-quick-connect'
API_URL = f'https://api.github.com/repos/{REPOSITORY}/releases/latest'
RELEASE_BASE = f'https://github.com/{REPOSITORY}/releases'
DOWNLOAD_HOSTS = {'github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}
METADATA_LIMIT = 2 * 1024 * 1024


class Cancelled(Exception):
    pass


def version_tuple(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}', value):
        raise ValueError('업데이트 버전 정보를 확인할 수 없습니다.')
    return tuple(map(int, value.split('.')))


def trusted_url(value, hosts):
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme != 'https' or parsed.hostname not in hosts or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError('공식 다운로드 주소를 확인할 수 없습니다.')
    return value


class TrustedRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        trusted_url(newurl, DOWNLOAD_HOSTS if request.host != 'api.github.com' else {'api.github.com'})
        return super().redirect_request(request, fp, code, message, headers, newurl)


def open_url(url):
    trusted_url(url, DOWNLOAD_HOSTS | {'api.github.com'})
    request = urllib.request.Request(url, headers={'User-Agent': 'MobaQuickConnect/' + core.VERSION,
                                                   'Accept': 'application/vnd.github+json' if url == API_URL else 'application/octet-stream'})
    return urllib.request.build_opener(TrustedRedirects()).open(request, timeout=20)


@dataclass(frozen=True)
class Asset:
    name: str
    url: str
    size: int
    sha256: str


@dataclass(frozen=True)
class Release:
    version: str
    notes: str
    url: str
    installer: Asset
    payload: Asset

    def newer_than(self, current):
        return version_tuple(self.version) > version_tuple(current)

    @property
    def size(self):
        return self.installer.size + self.payload.size


def parse_release(data):
    if not isinstance(data, dict) or data.get('draft') is not False or data.get('prerelease') is not False:
        raise ValueError('정식 업데이트 정보를 확인할 수 없습니다.')
    tag = data.get('tag_name', '')
    if not isinstance(tag, str) or not tag.startswith('v'):
        raise ValueError('업데이트 버전 정보를 확인할 수 없습니다.')
    version = tag[1:]; version_tuple(version)
    url = RELEASE_BASE + '/tag/' + tag
    if data.get('html_url') != url:
        raise ValueError('공식 배포 정보를 확인할 수 없습니다.')
    assets = data.get('assets', [])
    if not isinstance(assets, list):
        raise ValueError('다운로드 파일 정보를 확인할 수 없습니다.')
    def asset(name, limit):
        matches = [a for a in assets if isinstance(a, dict) and a.get('name') == name]
        if len(matches) != 1:
            raise ValueError('업데이트 파일이 아직 준비되지 않았습니다. 잠시 후 다시 확인하세요.')
        item = matches[0]; address = RELEASE_BASE + '/download/' + tag + '/' + name
        size = item.get('size'); digest = item.get('digest', '')
        if item.get('browser_download_url') != address or type(size) is not int or not 0 < size <= limit:
            raise ValueError('다운로드 파일 정보를 확인할 수 없습니다.')
        if not isinstance(digest, str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', digest):
            raise ValueError('다운로드 파일의 검증 정보가 아직 준비되지 않았습니다. 잠시 후 다시 확인하세요.')
        return Asset(name, address, size, digest[7:])
    notes = data.get('body', '')
    return Release(version, notes[:20000] if isinstance(notes, str) else '', url,
                   asset('Install.cmd', 256 * 1024), asset(f'moba-quick-connect-v{version}-payload.zip', 120 * 1024 * 1024))


def check_latest():
    with open_url(API_URL) as response:
        trusted_url(response.geturl(), {'api.github.com'})
        raw = response.read(METADATA_LIMIT + 1)
    if len(raw) > METADATA_LIMIT:
        raise ValueError('업데이트 정보가 너무 큽니다.')
    try:
        return parse_release(json.loads(raw))
    except (json.JSONDecodeError, UnicodeError, TypeError) as exc:
        raise ValueError('업데이트 정보를 읽을 수 없습니다. 다시 확인하세요.') from exc


def check_cancelled(cancel):
    if cancel():
        raise Cancelled()


@dataclass(frozen=True)
class Download:
    release: Release
    directory: Path

    @property
    def installer(self):
        return self.directory / 'Install.cmd'

    @property
    def payload(self):
        return self.directory / '_support' / self.release.payload.name

    def verify(self):
        for path, asset in ((self.installer, self.release.installer), (self.payload, self.release.payload)):
            if path.is_symlink() or not path.is_file() or path.stat().st_size != asset.size:
                raise ValueError('다운로드한 파일이 변경됐습니다. 다시 다운로드하세요.')
            with path.open('rb') as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != asset.sha256:
                    raise ValueError('다운로드한 파일이 변경됐습니다. 다시 다운로드하세요.')


def download(release, directory, progress=lambda done, total: None, cancel=lambda: False):
    # Revalidate even when called by another local component, without trusting
    # a hand-built Release instance as authority to fetch arbitrary addresses.
    version_tuple(release.version)
    if release.installer.name != 'Install.cmd' or release.payload.name != f'moba-quick-connect-v{release.version}-payload.zip':
        raise ValueError('업데이트 파일 이름을 확인할 수 없습니다.')
    for asset, limit in ((release.installer, 256 * 1024), (release.payload, 120 * 1024 * 1024)):
        if asset.url != RELEASE_BASE + '/download/v' + release.version + '/' + asset.name:
            raise ValueError('공식 다운로드 주소를 확인할 수 없습니다.')
        if type(asset.size) is not int or not 0 < asset.size <= limit or not re.fullmatch('[0-9a-f]{64}', asset.sha256):
            raise ValueError('다운로드 검증 정보를 확인할 수 없습니다.')
    check_cancelled(cancel)
    directory = Path(directory); directory.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix='MobaQuickConnect-v' + release.version + '-', dir=directory))
    result = Download(release, stage); paths = (result.installer, result.payload); created = []
    count = 0
    try:
        progress(0, release.size)
        for path, asset in zip(paths, (release.installer, release.payload)):
            check_cancelled(cancel); path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('xb') as output:
                created.append(path)
                with open_url(asset.url) as response:
                    trusted_url(response.geturl(), DOWNLOAD_HOSTS)
                    size = 0; digest = hashlib.sha256()
                    while True:
                        check_cancelled(cancel); chunk = response.read(64 * 1024)
                        if not chunk: break
                        size += len(chunk)
                        if size > asset.size:
                            raise ValueError('다운로드 파일 크기가 배포 정보와 다릅니다. 다시 시도하세요.')
                        output.write(chunk); digest.update(chunk); count += len(chunk); progress(count, release.size)
                    if size != asset.size or digest.hexdigest() != asset.sha256:
                        raise ValueError('다운로드 검증에 실패했습니다. 다시 다운로드하세요.')
        check_cancelled(cancel); result.verify()
        return result
    except BaseException:
        for path in created: path.unlink(missing_ok=True)
        for path in (stage/'_support', stage):
            try: path.rmdir()
            except OSError: pass
        raise


def powershell_quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def install_command(bundle, parent_pid, previous_executable=None, *, pause_on_error=True):
    """Wait for this app to exit normally, verify again, then run its installer."""
    if type(parent_pid) is not int or parent_pid <= 0:
        raise ValueError('업데이트를 시작할 프로세스를 확인할 수 없습니다.')
    hashes = [(bundle.installer, bundle.release.installer.sha256), (bundle.payload, bundle.release.payload.sha256)]
    script = "$ErrorActionPreference='Stop'\n"
    # Native 5.1 can inherit a PowerShell 7 module path. Use the same .NET hash
    # primitive as Install.Core.ps1 rather than depending on Get-FileHash.
    script += "function Get-UpdateHash([string]$updatePath){$updateHasher=[Security.Cryptography.SHA256]::Create();$updateStream=$null;try{$updateStream=[IO.File]::OpenRead($updatePath);return [BitConverter]::ToString($updateHasher.ComputeHash($updateStream)).Replace('-','').ToLowerInvariant()}finally{if($updateStream){$updateStream.Dispose()};$updateHasher.Dispose()}}\n"
    script += f"$parent=Get-Process -Id {parent_pid} -ErrorAction SilentlyContinue\n"
    script += "if($parent -and -not $parent.WaitForExit(45000)){throw 'Quick Connect is still running. Close it and run Install.cmd.'}\n"
    # PowerShell can choose another provider location at startup when the
    # inherited directory contains wildcard characters such as brackets.
    script += 'Set-Location -LiteralPath ' + powershell_quote(bundle.directory) + '\n'
    if previous_executable:
        # One-file builds also have an outer bootloader process. Wait for that
        # exact executable to finish its cleanup, without stopping any process.
        script += "$old=" + powershell_quote(previous_executable) + ";$until=[DateTime]::UtcNow.AddSeconds(15)\n"
        script += "do{$running=@(Get-Process -Name 'MobaQuickConnect*' -ErrorAction SilentlyContinue|Where-Object {$_.Path -eq $old});if(-not $running.Count){break};Start-Sleep -Milliseconds 200}while([DateTime]::UtcNow -lt $until)\n"
        script += "if($running.Count){throw 'Quick Connect is still running. Close it and run Install.cmd.'}\n"
    for path, sha in hashes:
        if not re.fullmatch('[0-9a-f]{64}', sha): raise ValueError('다운로드 검증 정보를 확인하세요.')
        script += f"if((Get-UpdateHash {powershell_quote(path)}) -cne '{sha}'){{throw 'Downloaded update changed. Download it again.'}}\n"
    script += "$env:CLOUDRAGON_SETUP_NO_PAUSE='1'\n$env:CLOUDRAGON_SETUP_PAYLOAD_FILE=" + powershell_quote(bundle.payload) + '\n'
    script += '& ' + powershell_quote(bundle.installer) + "\nif($LASTEXITCODE -ne 0){throw 'Installation failed. The downloaded files are preserved.'}\n"
    error_log = powershell_quote(bundle.directory)
    pause = ";Read-Host 'Press Enter to close'" if pause_on_error else ''
    script = ("try{\n" + script + "}catch{Write-Host $_.Exception.Message;try{[IO.File]::WriteAllText((Join-Path " + error_log +
              " ('update-install-error-'+[Guid]::NewGuid().ToString('N')+'.txt')),$_.Exception.Message,[Text.UTF8Encoding]::new($false))}catch{}" + pause + ";exit 1}")
    return base64.b64encode(script.encode('utf-16le')).decode('ascii')


def launch_install(bundle, parent_pid, *, pause_on_error=True):
    if os.name != 'nt':
        raise ValueError('설치는 Windows에서 실행하세요. 다운로드한 폴더에서 Install.cmd를 실행할 수 있습니다.')
    bundle.verify()
    shell = Path(os.environ['WINDIR'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    return subprocess.Popen([str(shell), '-NoLogo', '-NoProfile', '-EncodedCommand', install_command(bundle, parent_pid, sys.executable if getattr(sys, 'frozen', False) else None, pause_on_error=pause_on_error)],
                            cwd=str(bundle.directory), creationflags=subprocess.CREATE_NEW_CONSOLE | subprocess.CREATE_NEW_PROCESS_GROUP)


def error_message(exc):
    if isinstance(exc, ValueError): return str(exc)
    if isinstance(exc, urllib.error.HTTPError) and exc.code in (403, 429):
        return '업데이트 서버의 요청 한도에 도달했습니다. 잠시 후 다시 시도하세요.'
    if isinstance(exc, OSError) and not isinstance(exc, urllib.error.URLError):
        return '파일을 다운로드하지 못했습니다. 네트워크 연결과 다운로드 폴더의 공간·권한을 확인하세요.'
    return '업데이트 서버에 연결하지 못했습니다. 네트워크 연결을 확인하고 다시 시도하세요.'
