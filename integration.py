"""Add bookmarks to the user's existing MobaXterm deployment.

No private key/password content is read. Existing file bytes are preserved;
only new bookmark lines/sections are inserted. Running INIs are never written.
Portable shared-session publishers must finish before their source is edited.
"""
from __future__ import annotations

from contextlib import contextmanager
import ctypes
from ctypes import wintypes as W
from dataclasses import asdict, dataclass
import hashlib
import locale
import ntpath
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import uuid

import psutil
import core
import session_state
import moba_ui


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def decode(raw):
    for enc in ("utf-8-sig", locale.getencoding(), "cp949", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeError:
            pass
    raise ValueError("MobaXterm 파일의 인코딩을 확인하세요.")


def sections(raw):
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")) or b"\x00" in raw:
        raise ValueError("이 설정 파일의 인코딩은 직접 편집할 수 없습니다.")
    matches = list(re.finditer(rb"(?m)^(?:\xef\xbb\xbf)?\[([^\r\n\]]+)\][ \t]*(?:\r?\n|$)", raw))
    return [(m.group(1).decode("ascii", errors="replace"), m.start(),
             matches[i + 1].start() if i + 1 < len(matches) else len(raw)) for i, m in enumerate(matches)]


def section_values(raw, section):
    found = next(((s, e) for name, s, e in sections(raw) if name.casefold() == section.casefold()), None)
    if not found:
        return {}
    values = {}
    for line in raw[found[0]:found[1]].splitlines()[1:]:
        if b"=" in line and not line.startswith((b";", b"#")):
            key, value = line.split(b"=", 1)
            values[key.decode("ascii", errors="replace").strip()] = decode(value).strip()
    return values


def expand_moba_dirs(value):
    for marker, variable in (('_LocalAppDataDir_', 'LOCALAPPDATA'), ('_ProfileDir_', 'USERPROFILE')):
        directory = os.environ.get(variable)
        if directory:
            value = re.sub(re.escape(marker), lambda _: directory, value, flags=re.I)
    return os.path.expandvars(os.path.expanduser(value))


def shared_files(ini):
    raw = Path(ini).read_bytes()
    result = []
    for name, _, _ in sections(raw):
        if re.fullmatch(r"SharedSessions\d+", name, re.I):
            settings = section_values(raw, name)
            if settings.get('BackendProto', '0') not in ('', '0'):
                raise ValueError('외부 서버의 공유 세션은 직접 반영할 수 없습니다. 로컬 세션 파일을 사용하세요.')
            value = settings.get("FilePath", "")
            if value and "://" not in value:
                value = expand_moba_dirs(value)
                if os.name != 'nt':
                    value = value.replace('\\', os.sep)
                path = Path(value)
                result.append((name, path if path.is_absolute() else Path(ini).parent / path))
    return result


def same_connection(record, row):
    try:
        parts = record.split(b"#")
        fields = [decode(v) for v in parts[2].split(b"%")]
        if row["protocol"] == "SSH" and fields[0] == "0":
            actual = (fields[1], fields[2], fields[3], fields[14], fields[8], fields[9], fields[10], fields[15])
        elif row["protocol"] == "RDP" and fields[0] == "4":
            actual = (fields[1], fields[2], fields[3], "", fields[13], fields[14], fields[15], fields[18])
        else:
            return False
        expected = tuple(row[f] for f in ("host", "port", "user", "key_path", "bastion_host", "bastion_port", "bastion_user", "bastion_key_path"))
        actual, expected = list(actual), list(expected)
        for field in (3, 7):
            actual[field] = ntpath.normcase(ntpath.normpath(expand_moba_dirs(actual[field]))) if actual[field] else ''
            expected[field] = ntpath.normcase(ntpath.normpath(expand_moba_dirs(expected[field]))) if expected[field] else ''
        # Empty unused gateway port/user fields are semantically irrelevant.
        if not expected[4]:
            actual = actual[:4] + ["", "", "", ""]
        return actual == expected
    except (IndexError, ValueError, UnicodeError):
        return False


class BookmarkConflict(ValueError):
    """A reviewed record fingerprint, never its opaque/private native fields."""
    def __init__(self, reference, wanted, record, *, entries=None):
        self.key = session_state.identity(reference)
        self.wanted = wanted
        self.record_count = len(entries) if entries else 1
        self.sections = [entry.section for entry in entries] if entries else []
        self.record_sha256 = bookmark_fingerprint(entries) if entries else digest(record)
        self.existing_records = [self.describe(reference, entry.record) for entry in entries] if entries else [self.describe(reference, record)]
        self.existing = self.existing_records[0]
        super().__init__('MobaXterm에서도 연결이 변경되었습니다. 기존 세션을 보존했습니다: ' + reference['name'])

    @staticmethod
    def describe(reference, record):
        existing = {'folder': reference['folder'], 'name': reference['name']}
        try:
            fields = [decode(v) for v in record.split(b'#')[2].split(b'%')]
            if fields[0] == '0':
                indices = (('host',1),('port',2),('user',3),('key_path',14),('bastion_host',8),
                           ('bastion_port',9),('bastion_user',10),('bastion_key_path',15))
                existing['protocol'] = 'SSH'
            elif fields[0] == '4':
                indices = (('host',1),('port',2),('user',3),('bastion_host',13),
                           ('bastion_port',14),('bastion_user',15),('bastion_key_path',18))
                existing['protocol'] = 'RDP'
            else:
                indices = ()
            existing.update({field: fields[index] for field, index in indices})
        except (IndexError, ValueError, UnicodeError):
            pass
        return existing


@dataclass
class BookmarkEntry:
    section: str
    start: int
    end: int
    record: bytes


def bookmark_groups(raw, *, only=None):
    """Retain every matching occurrence instead of silently choosing one."""
    groups = {}
    for name, start, end in sections(raw):
        if not re.fullmatch(r'Bookmarks(?:_\d+)?', name, re.I):
            continue
        folder = section_values(raw[start:end], name).get('SubRep', '').casefold()
        at = start
        for line in raw[start:end].splitlines(keepends=True):
            if b'=#' in line and not line.lstrip().startswith((b';', b'#')):
                title, record = line.rstrip(b'\r\n').split(b'=', 1)
                key = (folder, decode(title).casefold())
                if only is None or key in only:
                    groups.setdefault(key, []).append(BookmarkEntry(name, at, at + len(line), record))
            at += len(line)
    return groups


def bookmark_fingerprint(entries):
    if len(entries) == 1:
        return digest(entries[0].record)
    # Length framing includes count, location and opaque native options. A
    # review of one duplicate can never authorize replacing a different set.
    content = bytearray(b'quick-connect-bookmark-group-v1\0')
    for entry in entries:
        for value in (entry.section.encode('utf-8'), entry.record):
            content.extend(len(value).to_bytes(8, 'big')); content.extend(value)
    return digest(content)


def merge_bookmarks(raw, rows):
    """Preserve mixed-encoding original bytes and every unrelated section."""
    rows = core.validate_batch(rows)
    parsed = sections(raw)
    folders, identifiers = {}, set()
    for name, start, end in parsed:
        identifiers.add(name.casefold())
        if not re.fullmatch(r"Bookmarks(?:_\d+)?", name, re.I):
            continue
        folder = section_values(raw[start:end], name).get("SubRep", "").casefold()
        existing = {}
        for line in raw[start:end].splitlines()[1:]:
            if b"=#" in line and not line.lstrip().startswith((b';', b'#')):
                label, record = line.split(b"=", 1)
                existing[decode(label).casefold()] = record
        if folder in folders:
            folders[folder][1].update(existing)
        else:
            folders[folder] = (end, existing)
    grouped = {}
    for row in rows:
        folder = row["folder"].casefold()
        if folder in folders and row["name"].casefold() in folders[folder][1]:
            if not same_connection(folders[folder][1][row["name"].casefold()], row):
                raise ValueError(f"{row['name']}: 같은 이름의 기존 세션이 있습니다.")
            continue
        grouped.setdefault(folder, []).append(row)
    newline = b"\r\n" if b"\r\n" in raw or not raw else b"\n"
    encoding = "utf-8" if raw.startswith(b"\xef\xbb\xbf") else locale.getencoding() if os.name == "nt" else "cp949"
    inserts = {}
    suffix = bytearray()
    for folder, items in grouped.items():
        try:
            lines = newline.join(core.session_line(row).encode(encoding, errors="strict") for row in items) + newline
            if folder in folders:
                at = folders[folder][0]
                inserts[at] = inserts.get(at, b"") + (newline if at and raw[at-1:at] != b"\n" else b"") + lines
            else:
                index = 0
                while ("bookmarks" if index == 0 else f"bookmarks_{index}") in identifiers:
                    index += 1
                section = "Bookmarks" if index == 0 else f"Bookmarks_{index}"
                identifiers.add(section.casefold())
                suffix += (b"[" + section.encode() + b"]" + newline + b"SubRep=" +
                           items[0]["folder"].encode(encoding) + newline + b"ImgNum=41" + newline + lines + newline)
        except UnicodeEncodeError:
            raise ValueError("이름이나 폴더에 현재 Windows 문자셋으로 저장할 수 없는 문자가 있습니다.") from None
    output = raw
    for at, data in sorted(inserts.items(), reverse=True):
        output = output[:at] + data + output[at:]
    if suffix:
        output += (newline if output and not output.endswith(b"\n") else b"") + bytes(suffix)
    return output, sum(len(v) for v in grouped.values())


def reconcile_bookmarks(raw, rows, managed, *, decisions=None, remove_selected=()):
    """Review a whole duplicate group before replacing it; skip preserves all."""
    requested = {(r['folder'].casefold(), r['name'].casefold()): r for r in rows}
    previous = {(r['folder'].casefold(), r['name'].casefold()): r for r in managed}
    removals = []
    decisions = decisions or {}
    relevant = requested.keys() | previous.keys() | set(remove_selected)
    # A skipped connection must stay skipped even if Moba removes it while
    # closing. Never recreate it from the shared draft in that case.
    kept = {key for key, choice in decisions.items() if choice.get('action') == 'keep'} & relevant
    for key, entries in bookmark_groups(raw, only=relevant).items():
        wanted = requested.get(key)
        choice = decisions.get(key, {})
        if key in remove_selected:
            # Deactivation targets the exact folder/name, including duplicates.
            removals.extend((entry.start, entry.end) for entry in entries)
        elif choice.get('action') == 'keep':
            kept.add(key)
        elif choice.get('action') == 'replace' and choice.get('sha256') == bookmark_fingerprint(entries):
            removals.extend((entry.start, entry.end) for entry in entries)
        elif len(entries) == 1 and wanted and same_connection(entries[0].record, wanted):
            pass
        elif len(entries) == 1 and key in previous and same_connection(entries[0].record, previous[key]) and not choice:
            removals.append((entries[0].start, entries[0].end))
        else:
            raise BookmarkConflict(wanted or previous[key], wanted, entries[0].record, entries=entries)
    for start, end in sorted(removals, reverse=True):
        raw = raw[:start] + raw[end:]
    rows = [row for row in rows if session_state.identity(row) not in kept]
    if not rows:
        return raw, len(removals)
    result, added = merge_bookmarks(raw, rows)
    return result, added + len(removals)


@dataclass
class Target:
    exe: str
    ini: str
    session_file: str
    launcher: str = ""
    launcher_sha256: str = ""
    pending: str = ""
    shared: bool = False

    def to_dict(self):
        return asdict(self)


def process_ini(exe, command):
    for i, value in enumerate(command[:-1]):
        if value.lower() == "-i":
            return str(Path(command[i + 1]).resolve())
    portable = Path(exe).parent / "MobaXterm.ini"
    if portable.is_file():
        return str(portable.resolve())
    if os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Mobatek\MobaXterm") as handle:
                path = winreg.QueryValueEx(handle, "LastIniPath")[0]
                if Path(path).is_file():
                    return str(Path(path).resolve())
        except OSError:
            pass
    return str(Path(os.environ.get("APPDATA", "")) / "MobaXterm/MobaXterm.ini")


def running_moba():
    result = []
    for process in psutil.process_iter(["pid", "name"]):
        if not str(process.info.get("name", "")).lower().startswith("mobaxterm"):
            continue
        try:
            exe, args = process.exe(), process.cmdline()
            if exe:
                result.append((process.pid, exe, process_ini(exe, args)))
        except (psutil.AccessDenied, psutil.NoSuchProcess, OSError):
            continue
    return result


def describe_target(exe, ini):
    ini = Path(ini).resolve()
    if not ini.is_file():
        raise ValueError("MobaXterm 설정 파일을 찾을 수 없습니다.")
    shares = shared_files(ini)
    if len(shares) > 1:
        raise ValueError("공유 세션 파일이 여러 개입니다. 등록할 설정 파일을 확인하세요.")
    if not shares:
        return Target(str(exe), str(ini), str(ini))
    section, view = shares[0]
    pending = ini.parent / "pending-edit.json"
    # Known existing portable deployment: source and view must never be edited
    # independently while its exit-time publisher is active.
    directory = Path(exe).parent
    launcher = directory / "Start-MobaXterm.cmd"
    script = directory / "Start-MobaXterm.ps1"
    template = directory / "MobaXterm.ini"
    source = directory.parent / "mobaxterm-sessions.mxtsessions"
    if view.resolve() == (ini.parent / "sessions-local.mxtsessions").resolve() and all(
            p.is_file() for p in (launcher, script, template, source)):
        script_text = script.read_text(encoding="utf-8-sig")
        declared = dict(shared_files(template)).get(section)
        if (declared and declared.resolve() == source.resolve() and "Publish-MobaSource" in script_text
                and "pending-edit.json" in script_text):
            return Target(str(exe), str(ini), str(source.resolve()), str(launcher),
                          digest(launcher.read_bytes()), str(pending), True)
    if pending.exists():
        raise ValueError("공유 세션 실행기의 원본 경로를 확인하지 못했습니다. 기존 편집은 보존했습니다.")
    if not view.is_file():
        raise ValueError("공유 세션 파일을 찾을 수 없습니다.")
    return Target(str(exe), str(ini), str(view.resolve()), shared=True)


def find_target(exe="", remembered=None, preferred_pid=None):
    candidates = running_moba()
    # Old Quick Connect scratch windows are not the user's original profile.
    candidates = [c for c in candidates if not Path(c[2]).is_relative_to(core.local_root() / "launches")]
    if preferred_pid:
        exact = [c for c in candidates if c[0] == preferred_pid]
        if exact:
            return describe_target(exact[0][1], exact[0][2])
    if exe:
        selected = [c for c in candidates if os.path.normcase(c[1]) == os.path.normcase(exe)]
        if selected:
            candidates = selected
    contexts = {(os.path.normcase(c[1]), os.path.normcase(c[2])): c for c in candidates}
    if len(contexts) == 1:
        current = next(iter(contexts.values()))
        return describe_target(current[1], current[2])
    if len(contexts) > 1:
        raise ValueError("여러 MobaXterm 설정이 열려 있습니다. 대상 MobaXterm에서 단축키로 열어주세요.")
    if remembered:
        target = Target(**remembered)
        if all(Path(p).is_file() for p in (target.exe, target.ini, target.session_file)):
            return target
    if exe and Path(exe).is_file():
        return describe_target(exe, process_ini(exe, []))
    raise ValueError("MobaXterm을 먼저 실행해주세요.")


def matching_pids(target):
    return [pid for pid, exe, ini in running_moba() if os.path.normcase(exe) == os.path.normcase(target.exe)
            and os.path.normcase(ini) == os.path.normcase(target.ini)]


def find_import_ini(exe='', remembered=None, preferred_pid=None):
    """Read-side discovery: multiple shared views and live publishers are valid."""
    candidates = [c for c in running_moba() if not Path(c[2]).is_relative_to(core.local_root() / 'launches')]
    if preferred_pid:
        chosen = [c for c in candidates if c[0] == preferred_pid]
        if chosen:
            return Path(chosen[0][2])
    if exe:
        selected = [c for c in candidates if core.path_identity(c[1]) == core.path_identity(exe)]
        if selected:
            candidates = selected
    contexts = {core.path_identity(c[2]): c[2] for c in candidates}
    if len(contexts) == 1:
        return Path(next(iter(contexts.values())))
    if len(contexts) > 1:
        raise ValueError('여러 MobaXterm 설정이 열려 있습니다. 가져올 설정 파일을 직접 선택하세요.')
    if remembered and Path(remembered.get('ini', '')).is_file():
        return Path(remembered['ini'])
    if exe:
        ini = Path(process_ini(exe, []))
        if ini.is_file():
            return ini
    raise ValueError('MobaXterm을 실행하거나 가져올 설정 파일을 직접 선택하세요.')


def request_normal_close(pids):
    """Application feature: WM_CLOSE only. Never terminate a MobaXterm process."""
    if not pids or os.name != "nt":
        return 0
    user = ctypes.WinDLL("user32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    user.EnumWindows.argtypes = [callback_type, W.LPARAM]
    user.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
    user.GetWindow.argtypes = [W.HWND, W.UINT]
    user.GetWindow.restype = W.HWND
    user.GetWindowTextLengthW.argtypes = [W.HWND]
    user.GetWindowTextW.argtypes = [W.HWND, W.LPWSTR, ctypes.c_int]
    user.GetClassNameW.argtypes = [W.HWND, W.LPWSTR, ctypes.c_int]
    user.GetWindowRect.argtypes = [W.HWND, ctypes.POINTER(W.RECT)]
    user.PostMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
    posted = 0
    @callback_type
    def close_window(hwnd, _):
        nonlocal posted
        pid = W.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and user.GetWindowTextLengthW(hwnd) > 0:
            bounds, title, kind = W.RECT(), ctypes.create_unicode_buffer(512), ctypes.create_unicode_buffer(256)
            user.GetWindowTextW(hwnd, title, len(title))
            user.GetClassNameW(hwnd, kind, len(kind))
            if kind.value.casefold() != 'tmobaxtermform' and user.GetWindow(hwnd, 4):
                return True
            if (user.GetWindowRect(hwnd, ctypes.byref(bounds)) and bounds.right - bounds.left >= 320
                    and bounds.bottom - bounds.top >= 160 and not title.value.startswith('GDI+ Window')):
                posted += bool(user.PostMessageW(hwnd, 0x10, 0, 0))
        return True
    user.EnumWindows(close_window, 0)
    return posted


def wait_for_window(target, *, timeout=20):
    """A process may exist before it can receive a bookmark/open request."""
    if os.name != 'nt':
        return
    user = ctypes.WinDLL('user32', use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    user.EnumWindows.argtypes = [callback_type, W.LPARAM]
    user.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
    user.GetWindow.argtypes = [W.HWND, W.UINT]
    user.GetWindow.restype = W.HWND
    user.GetWindowTextLengthW.argtypes = [W.HWND]
    user.GetWindowTextW.argtypes = [W.HWND, W.LPWSTR, ctypes.c_int]
    user.GetClassNameW.argtypes = [W.HWND, W.LPWSTR, ctypes.c_int]
    user.GetWindowRect.argtypes = [W.HWND, ctypes.POINTER(W.RECT)]
    deadline = time.monotonic() + timeout
    while True:
        pids = matching_pids(target)
        ready = None
        best_score = (-1, 0)
        @callback_type
        def inspect(hwnd, _):
            nonlocal ready, best_score
            pid = W.DWORD()
            user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value in pids and user.GetWindowTextLengthW(hwnd) > 0:
                bounds, title, kind = W.RECT(), ctypes.create_unicode_buffer(512), ctypes.create_unicode_buffer(256)
                user.GetWindowTextW(hwnd, title, len(title))
                user.GetClassNameW(hwnd, kind, len(kind))
                main = kind.value.casefold() == 'tmobaxtermform'
                if not main and user.GetWindow(hwnd, 4):
                    return True
                if user.GetWindowRect(hwnd, ctypes.byref(bounds)):
                    width, height = bounds.right - bounds.left, bounds.bottom - bounds.top
                    score = (int(main), width * height)
                    if width >= 320 and height >= 160 and score > best_score and not title.value.startswith('GDI+ Window'):
                        ready, best_score = hwnd, score
            return True
        user.EnumWindows(inspect, 0)
        if ready:
            return ready
        if time.monotonic() >= deadline:
            raise ValueError('MobaXterm 창이 아직 준비되지 않았습니다. 창이 열린 뒤 활성화 후 열기를 다시 누르세요.')
        time.sleep(.15)


def restart(target):
    if target.launcher:
        if digest(Path(target.launcher).read_bytes()) != target.launcher_sha256:
            raise ValueError("MobaXterm 실행기가 변경됐습니다. 경로를 다시 확인하세요.")
        shell = ctypes.WinDLL("shell32", use_last_error=True)
        shell.ShellExecuteW.argtypes = [W.HWND, W.LPCWSTR, W.LPCWSTR, W.LPCWSTR, W.LPCWSTR, ctypes.c_int]
        shell.ShellExecuteW.restype = ctypes.c_ssize_t
        if shell.ShellExecuteW(None, "open", target.launcher, None, str(Path(target.launcher).parent), 0) <= 32:
            raise OSError("기존 MobaXterm 실행기를 열지 못했습니다.")
    else:
        subprocess.Popen([target.exe, "-i", target.ini], shell=False, cwd=str(Path(target.exe).parent))


def active_view_contains(target, rows, managed=None, *, decisions=None, remove_selected=()):
    views = list(dict(shared_files(target.ini)).values()) if target.shared else [Path(target.ini)]
    for view in views:
        try:
            merger = lambda raw, requested: reconcile_bookmarks(raw, requested, managed or [], decisions=decisions, remove_selected=remove_selected)
            if view.is_file() and merger(view.read_bytes(), rows)[1] == 0:
                return True
        except ValueError:
            continue
    return False


@contextmanager
def registration_lock(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    stream = (root / "registration.lock").open("a+b")
    try:
        stream.seek(0, 2)
        if not stream.tell():
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        yield
    finally:
        stream.close()


def atomic_replace(path, before, after, backup_root):
    path, backup_root = Path(path), Path(backup_root)
    backup_root.mkdir(parents=True, exist_ok=True)
    backup = backup_root / (time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:10] + "-" + path.name + ".bak")
    with backup.open("xb") as output:
        output.write(before)
    if path.read_bytes() != before:
        raise ValueError("등록 대상이 다른 작업에서 변경됐습니다. 기존 파일을 보존했습니다.")
    fd, temporary = tempfile.mkstemp(prefix=".quick-connect-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(after)
            output.flush()
            os.fsync(output.fileno())
        if path.read_bytes() != before:
            raise ValueError("등록 대상이 변경됐습니다. 다시 시도해주세요.")
        os.replace(temporary, path)
        if path.read_bytes() != after:
            raise OSError("세션 저장 결과가 일치하지 않습니다.")
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return str(backup)


def bookmark_records(raw, *, only=None):
    records = {}
    for key, entries in bookmark_groups(raw, only=only).items():
        if len(entries) != 1:
            raise ValueError('같은 폴더와 이름의 Moba 세션이 여러 개 있습니다. 기존 파일을 보존했습니다.')
        records[key] = entries[0].record
    return records


def resume_records(raw, rows, target, root):
    """Restore native options from private snapshots only for unchanged rows."""
    output = raw
    for row in rows:
        path = Path(root) / 'paused-records' / session_state.snapshot_name(target, row)
        if not path.is_file():
            continue
        record = path.read_bytes()
        if not same_connection(record, row):
            continue  # The user edited this connection while it was paused.
        # Replace only the matching generated record in its exact section.
        for name, start, end in sections(output):
            if not re.fullmatch(r'Bookmarks(?:_\d+)?', name, re.I):
                continue
            if section_values(output, name).get('SubRep', '').casefold() != row['folder'].casefold():
                continue
            at = start
            for line in output[start:end].splitlines(keepends=True):
                bare = line.rstrip(b'\r\n')
                if b'=#' in bare:
                    title, current = bare.split(b'=', 1)
                    if decode(title).casefold() == row['name'].casefold() and same_connection(current, row):
                        output = output[:at] + title + b'=' + record + line[len(bare):] + output[at+len(line):]
                        break
                at += len(line)
    return output


def open_session(target, row, *, allow_missing_keys=()):
    """Select and open a bookmark in the verified, already-running native profile."""
    row = core.normalize(row, check_keys=True, allow_missing_keys=allow_missing_keys)
    if not matching_pids(target):
        raise ValueError('복원된 MobaXterm 세션을 확인한 뒤 다시 열어주세요.')
    hwnd = wait_for_window(target)
    if os.name == 'nt' and hwnd:
        user = ctypes.WinDLL('user32', use_last_error=True)
        user.ShowWindowAsync.argtypes = [W.HWND, ctypes.c_int]
        user.SetForegroundWindow.argtypes = [W.HWND]
        user.ShowWindowAsync(hwnd, 9)
        user.ShowWindowAsync(hwnd, 9)  # Override inherited hidden-startup state too.
        user.SetForegroundWindow(hwnd)
    if not active_view_contains(target, [row]):
        raise ValueError('복원된 MobaXterm 세션을 확인한 뒤 다시 열어주세요.')
    views = [Path(target.ini), *(path for _, path in shared_files(target.ini))]
    matches = sum(session_state.identity(row) in bookmark_records(path.read_bytes(), only={session_state.identity(row)})
                  for path in dict.fromkeys(views) if path.is_file())
    if matches != 1:
        raise ValueError('같은 폴더와 이름의 세션이 여러 목록에 있습니다. MobaXterm에서 이름을 구분한 뒤 다시 열어주세요.')
    roots = ['User sessions', 'Sessions']
    raw = Path(target.ini).read_bytes()
    for section, _, _ in sections(raw):
        if re.fullmatch(r'SharedSessions\d+', section, re.I):
            settings = section_values(raw, section)
            roots.append(settings.get('FolderName', settings.get('SessionName', '')))
    return moba_ui.open_bookmark(hwnd, row, roots=roots,
                                 verify=lambda: active_view_contains(target, [row]))



def registration_scope(rows, managed=None, *, pause=None, resume=None, disabled=()):
    if pause is not None and resume is not None:
        raise ValueError('활성화와 비활성화를 동시에 실행할 수 없습니다.')
    remove_selected = {session_state.identity(row) for row in disabled}
    if pause is not None:
        managed = list(pause)
        remove_selected.update(session_state.identity(row) for row in pause)
        rows = []
    elif resume is not None:
        rows = list(resume)
        selected = {session_state.identity(row) for row in rows}
        managed = [row for row in (managed or []) if session_state.identity(row) in selected]
    return rows, managed, remove_selected


def preview_registration(target, rows, managed=None, *, pause=None, resume=None, decisions=None, disabled=()):
    rows, managed, removals = registration_scope(rows, managed, pause=pause, resume=resume, disabled=disabled)
    return reconcile_bookmarks(Path(target.session_file).read_bytes(), rows, managed or [],
                               decisions=decisions, remove_selected=removals)


def register(target, rows, root, progress=lambda message: None, *, timeout=25, managed=None, pause=None, resume=None, allow_missing_keys=(), decisions=None, disabled=(), restore=()):
    rows, managed, remove_selected = registration_scope(rows, managed, pause=pause, resume=resume, disabled=disabled)
    rows = core.validate_batch(rows, check_keys=True, allow_missing_keys=allow_missing_keys) if rows else []
    # Bulk reflection can restore a subset while still applying every other row.
    restoring = {session_state.identity(row) for row in [*(resume or []), *restore]}
    restore = [row for row in rows if session_state.identity(row) in restoring]
    if managed is not None:
        managed = core.validate_batch(managed) if managed else []
    merger = lambda raw, requested: reconcile_bookmarks(raw, requested, managed or [], decisions=decisions, remove_selected=remove_selected)
    skipped = [key for key, choice in (decisions or {}).items() if choice.get('action') == 'keep']
    source = Path(target.session_file)
    with registration_lock(root):
        # Detect conflicts before interrupting an existing window.
        if target.shared and section_values(source.read_bytes(), "SharedSettings").get("AllowedEditors", "") != "*":
            raise ValueError("공유 세션이 읽기 전용입니다. 기존 편집 허용 설정을 확인해주세요.")
        original = source.read_bytes()
        _, requested_additions = merger(original, rows)
        pids = matching_pids(target)
        # Explicit pause/resume also refreshes Moba's in-memory session cache.
        # A shared file can be current while the running UI still holds an old
        # host for the same name; never open that stale record on activation.
        if not pause and not restore and not disabled and not requested_additions and pids and active_view_contains(target, rows, managed, decisions=decisions):
            return {"added": 0, "requested": len(rows), "target": target.to_dict(), "backup": None,
                    "source_sha256": digest(original), "active_view_verified": True, 'skipped': skipped}
        pending = Path(target.pending) if target.pending else None
        conflicts = pending.parent / "conflicts" if pending else None
        prior_conflicts = set(conflicts.glob("*")) if conflicts and conflicts.exists() else set()
        if pending and pending.exists() and not pids:
            raise ValueError("기존 공유 세션 편집이 마무리되지 않았습니다. pending 파일을 보존했습니다.")
        closed = False
        try:
            if pids:
                progress("MobaXterm을 종료합니다. 확인창이 뜨면 확인해주세요.")
                close_requests = request_normal_close(pids)
                deadline = time.monotonic() + timeout
                while matching_pids(target):
                    if time.monotonic() > deadline:
                        raise ValueError("MobaXterm 종료 확인창을 처리한 뒤 다시 등록해주세요.")
                    # A newly restarted instance may not have a window yet.
                    # Send WM_CLOSE once a window exists; never accept a dialog.
                    if close_requests == 0:
                        close_requests = request_normal_close(matching_pids(target))
                    time.sleep(0.15)
                closed = True
            if pending:
                deadline = time.monotonic() + 15
                while pending.exists() and time.monotonic() < deadline:
                    time.sleep(0.15)
                if pending.exists():
                    raise ValueError("기존 공유 세션 게시가 끝나지 않았습니다. 파일은 변경하지 않았습니다.")
                if conflicts and conflicts.exists() and set(conflicts.glob("*")) - prior_conflicts:
                    raise ValueError("기존 공유 세션에 동기화 충돌이 있습니다. 충돌 사본을 보존했습니다.")
            if matching_pids(target):
                raise ValueError("MobaXterm이 다시 실행됐습니다. 실행 중 설정은 변경하지 않았습니다.")
            progress("기존 세션에 추가합니다.")
            before = source.read_bytes()
            after, count = merger(before, rows)
            if pause or disabled:
                records = bookmark_groups(before, only=remove_selected)
                directory = Path(root) / 'paused-records'
                directory.mkdir(parents=True, exist_ok=True)
                for row in [*(pause or []), *disabled]:
                    entries = records.get(session_state.identity(row), [])
                    if entries:
                        # The complete original file is backed up atomically
                        # below. Restore one matching connection on activation.
                        entry = next((e for e in entries if same_connection(e.record, row)), entries[0])
                        core.Store(root)._atomic(directory / session_state.snapshot_name(target, row), entry.record)
            if restore:
                present = bookmark_groups(before, only={session_state.identity(row) for row in restore})
                after = resume_records(after, [row for row in restore if session_state.identity(row) not in present
                                             and session_state.identity(row) not in skipped], target, root)
            backup = atomic_replace(source, before, after, Path(root) / "backups") if after != before else None
            restart(target)
            deadline = time.monotonic() + 20
            while not matching_pids(target) and time.monotonic() < deadline:
                time.sleep(0.2)
            if not matching_pids(target):
                raise ValueError("세션은 저장됐으나 기존 MobaXterm의 재실행을 확인하지 못했습니다.")
            # Prove the refreshed active shared view contains the requested records.
            if not active_view_contains(target, rows, managed, decisions=decisions, remove_selected=remove_selected):
                raise ValueError("세션은 저장됐으나 현재 MobaXterm 목록의 반영을 확인하지 못했습니다.")
            return {"added": count, "requested": len(rows), "target": target.to_dict(), "backup": backup,
                    "source_sha256": digest(after), "active_view_verified": True, 'skipped': skipped}
        except Exception:
            if closed and not matching_pids(target) and not (pending and pending.exists()):
                restart(target)
            raise
