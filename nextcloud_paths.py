"""Map EagerSync references to this PC's sync folders; never read key contents.

Only exact relative paths are considered. No basename searches, downloads,
client configuration writes or changes to synchronization state.
"""
from dataclasses import dataclass
import configparser
import ntpath
import os
from pathlib import Path
import re


def safe_relative(value):
    if len(str(value)) > 1024:
        return None
    parts = str(value).replace('\\', '/').split('/')
    if not parts or any(not p or p in ('.', '..') or any(ord(c) < 32 or c in ':#%?=' for c in p) for p in parts):
        return None
    return tuple(parts)


def legacy_reference(value):
    text = str(value).replace('\\', '/')
    if re.fullmatch(r'(?i)(?:[a-z]:|_CurrentDrive_:)/.+', text):
        anchor = re.search(r'(?i)(?:^|/)Nextcloud/EagerSync/(.+)$', text)
        if anchor:
            return safe_relative(anchor[1])
    return None


def under(value, root):
    """Lexical comparison also accepts a historical Windows path on test hosts."""
    value, root = (str(p).replace('\\', '/').rstrip('/') for p in (value, root))
    insensitive = os.name == 'nt' or bool(ntpath.splitdrive(value)[0])
    a, b = (value.casefold(), root.casefold()) if insensitive else (value, root)
    return value[len(root)+1:] if a.startswith(b + '/') else None


def is_file(value):
    try:
        return Path(value).is_file()
    except (OSError, ValueError):
        return False


def is_dir(value):
    try:
        return Path(value).is_dir()
    except (OSError, ValueError):
        return False


@dataclass(frozen=True)
class SyncFolder:
    local: Path
    remote: tuple
    account: str = ''


def config_paths():
    roots = [Path(os.environ[k]) for k in ('APPDATA', 'LOCALAPPDATA') if os.environ.get(k)]
    roots.append(Path(os.environ.get('XDG_CONFIG_HOME', str(Path.home()/'.config'))))
    return list(dict.fromkeys(root/'Nextcloud'/'nextcloud.cfg' for root in roots))


def ini_value(value):
    if value.startswith('"') and value.endswith('"'):
        value = value[1:-1]
    if value.startswith('@'):
        return ''  # An unsupported Qt encoded value is never treated as a path.
    return re.sub(r'\\(x[0-9a-fA-F]{1,4}|[\\nrt])', lambda m:
        chr(int(m[1][1:], 16)) if m[1].startswith('x') else {'\\':'\\', 'n':'\n', 'r':'\r', 't':'\t'}[m[1]], value)


def read_sync_folders(paths=None):
    result = []
    for path in config_paths() if paths is None else paths:
        try:
            with Path(path).open('r', encoding='utf-8-sig') as stream:
                text = stream.read(1024 * 1024 + 1)
            if len(text) > 1024 * 1024:
                continue
            config = configparser.ConfigParser(interpolation=None, strict=False)
            config.optionxform = str
            config.read_string(text)
            groups = {}
            for key, value in config.items('Accounts'):
                match = re.fullmatch(r'(\d+)\\(Folders|Multifolders|FoldersWithPlaceholders)\\([^\\]+)\\(localPath|targetPath)', key, re.I)
                if match:
                    groups.setdefault((match[1], match[2], match[3]), {})[match[4].casefold()] = ini_value(value)
            for (account, _, _), values in groups.items():
                local, remote = values.get('localpath', ''), values.get('targetpath')
                if not local or remote is None or not Path(local).is_absolute():
                    continue
                prefix = remote.replace('\\', '/').strip('/')
                parts = safe_relative(prefix) if prefix else ()
                if parts is not None:
                    result.append(SyncFolder(Path(local), parts, str(path) + ':' + account))
        except (OSError, ValueError, configparser.Error):
            continue
    return result


class Resolver:
    def __init__(self, *, manual='', former_roots=(), shared=None, executable='', folders=None):
        self.manual = Path(manual) if manual else None
        self.former_roots = [Path(p) for p in former_roots if isinstance(p, str) and p]
        self.folders = list(read_sync_folders() if folders is None else folders)
        self.hints = []
        for value in (shared, executable):
            if not value:
                continue
            path = Path(value)
            for parent in path.parents:
                if parent.name.casefold() == 'eagersync' and is_dir(parent):
                    self.hints.append(parent)
                    break
                if parent.name.casefold() == 'nextcloud' and is_dir(parent/'EagerSync'):
                    self.hints.append(parent/'EagerSync')
                    break
            if self.hints:
                break  # The selected document is stronger evidence than the EXE.
        # A selected shared document identifies the local account when possible.
        matching = [f for f in self.folders if shared and under(shared, f.local) is not None]
        if matching:
            depth = max(len(str(f.local)) for f in matching)
            accounts = {f.account for f in matching if len(str(f.local)) == depth}
            self.folders = [f for f in self.folders if f.account in accounts]

    def reference(self, value):
        text = str(value).replace('\\', '/')
        if text.casefold().startswith('nextcloud:/eagersync/'):
            return safe_relative(text[len('nextcloud:/EagerSync/'):])
        if text.casefold().startswith('eagersync/'):
            return safe_relative(text[len('EagerSync/'):])
        if text.casefold().startswith('1keys/'):
            return safe_relative(text)
        # A concrete local root must win over the generic Windows anchor. The
        # local root itself may contain Nextcloud/EagerSync (even more than once).
        for root in ([self.manual] if self.manual else []) + sorted(self.hints, key=lambda p: len(str(p)), reverse=True):
            relative = under(text, root)
            if relative is not None:
                return safe_relative(relative)
        references, matched = set(), False
        folders = [f for f in self.folders if under(text, f.local) is not None]
        if folders:
            depth = max(len(str(f.local)) for f in folders)
            folders = [f for f in folders if len(str(f.local)) == depth]
        for folder in folders:
            relative = under(text, folder.local)
            if relative is None:
                continue
            matched = True
            parts = safe_relative(relative)
            remote = folder.remote + parts if parts else ()
            if remote and remote[0].casefold() == 'eagersync':
                references.add(remote[1:])
        if matched:
            return next(iter(references)) if len(references) == 1 else None
        for root in sorted(self.former_roots, key=lambda p: len(str(p)), reverse=True):
            relative = under(text, root)
            if relative is not None:
                return safe_relative(relative)
        return legacy_reference(text)

    @staticmethod
    def contained(root, relative):
        candidate = root.joinpath(*relative)
        try:
            if candidate.resolve().is_relative_to(root.resolve()):
                return str(candidate)
        except (OSError, ValueError, RuntimeError):
            pass
        return None

    def candidates(self, relative):
        roots = [self.manual] if self.manual else self.hints
        candidates = [self.contained(root, relative) for root in roots]
        if not roots:
            remote = ('EagerSync', *relative)
            matching = [f for f in self.folders if tuple(p.casefold() for p in remote[:len(f.remote)]) == tuple(p.casefold() for p in f.remote)]
            # A subtree mapping is more specific than its enclosing sync folder.
            if matching:
                depths = {account: max(len(f.remote) for f in matching if f.account == account) for account in {f.account for f in matching}}
                candidates = [self.contained(f.local, remote[len(f.remote):]) for f in matching if len(f.remote) == depths[f.account]]
        return list(dict.fromkeys(p for p in candidates if p is not None))

    def _lookup(self, value):
        reference = self.reference(value)
        if not reference:
            return str(value), '', False
        # Explicit folder selection takes priority over old paths on other drives.
        if not self.manual and is_file(value):
            return str(value), '', False
        candidates = self.candidates(reference)
        if len(candidates) > 1:
            return str(value), '같은 공통 경로가 여러 Nextcloud 폴더에 있습니다. 기본값 설정에서 이 PC의 EagerSync 폴더를 선택하세요.', False
        if len(candidates) == 1:
            normal = candidates[0]
            # Preserve a real, legitimately nested EagerSync directory. Recover
            # old growing prefixes only when one exact contained file exists.
            if reference[0].casefold() == 'eagersync' and not is_file(normal):
                repairs = []
                shorter = reference
                while len(shorter) > 1 and shorter[0].casefold() == 'eagersync':
                    shorter = shorter[1:]
                    repairs.extend(p for p in self.candidates(shorter) if is_file(p))
                repairs = list(dict.fromkeys(repairs))
                if len(repairs) == 1:
                    return repairs[0], '', True
                if len(repairs) > 1:
                    return str(value), '반복 경로의 복구 후보가 여러 개입니다. 키 파일을 직접 선택하세요.', False
            return normal, '', False
        return str(value), '이 PC의 EagerSync 폴더를 찾지 못했습니다. 기본값 설정에서 폴더를 선택하세요.', False

    def lookup(self, value):
        path, issue, _ = self._lookup(value)
        return path, issue

    def was_repaired(self, value):
        reference = self.reference(value)
        if not reference or reference[0].casefold() != 'eagersync':
            return False
        return self._lookup(value)[2]

    def identity_reference(self, value):
        reference = self.reference(value)
        if reference is None:
            return None
        if reference[0].casefold() != 'eagersync':
            return reference
        path, issue, _ = self._lookup(value)
        return self.reference(path) if not issue else reference

    def resolve(self, value):
        return self.lookup(value)[0]

    def describe(self, value):
        reference = self.reference(value)
        if not reference:
            return ''
        path, issue, repaired = self._lookup(value)
        if repaired:
            reference = self.reference(path)
        description = 'Nextcloud 공통 위치: EagerSync/' + '/'.join(reference) + '\n이 PC 경로: ' + path + ('\n' + issue if issue else '')
        if repaired:
            description += '\n반복된 EagerSync 접두어를 복구했습니다.\n입력 경로: ' + str(value)
        return description

    def root_label(self):
        if self.manual:
            return str(self.manual)
        roots = list(dict.fromkeys(self.hints or self.candidates(('_root_probe_',))))
        if not self.hints:
            roots = [str(Path(p).parent) for p in roots]
        return str(roots[0]) if len(roots) == 1 else ''
