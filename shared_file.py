"""A bound, synchronized .mobaquick.zip document; no MobaXterm side effects.

The sidecar lease coordinates this application's writers only. Cloud providers
and FoldTerm cannot be locked by it; compare twice and preserve a local backup.
"""
from contextlib import contextmanager
import copy
from dataclasses import dataclass
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import zipfile

import core
import portable

FILE_LIMIT = 16 * 1024 * 1024
CONTENT_LIMIT = 8 * 1024 * 1024  # FoldTerm shared-document limit, manifest included.


def identity(row):
    return (row['folder'].casefold(), row['name'].casefold())


def clean(rows):
    # Blank template rows are ignored, but partial edits must never become deletes.
    active = []
    for row in rows:
        if not str(row.get('host', '')).strip():
            if any(str(row.get(f, '')).strip() for f in ('name', 'bastion_host')):
                raise ValueError('입력 중인 연결의 접속 IP를 확인하세요.')
            continue
        active.append(row)
    return core.validate_batch(active) if active else []


@dataclass
class Conflict:
    key: tuple
    local: object
    remote: object
    merged: dict
    fields: list


class MergeConflict(ValueError):
    def __init__(self, conflicts):
        self.conflicts = conflicts
        super().__init__('다른 기기와 같은 연결을 변경했습니다. 비교 후 저장하세요.')


class KeyReview(ValueError):
    pass


def merge(base, local, remote, choices=None):
    maps = [{identity(r): r for r in rows} for rows in (base, local, remote)]
    ordered = dict.fromkeys(k for m in (maps[1], maps[2], maps[0]) for k in m)
    result, conflicts = [], []
    for key in ordered:
        b, l, r = (m.get(key) for m in maps)
        merged, fields = {}, []
        if l == r:
            value = l
        elif l == b:
            value = r
        elif r == b:
            value = l
        elif b is not None and l is not None and r is not None:
            for f in core.FIELDS:
                if l[f] == r[f] or r[f] == b[f]:
                    merged[f] = l[f]
                elif l[f] == b[f]:
                    merged[f] = r[f]
                else:
                    fields.append(f)
            value = merged
        else:
            fields = ['연결 추가 / 삭제']
            value = None
        if fields:
            conflict = Conflict(key, l, r, merged, fields)
            choice = (choices or {}).get(key)
            if choice not in ('local', 'remote'):
                conflicts.append(conflict)
                continue
            chosen = l if choice == 'local' else r
            value = {**chosen, **merged} if chosen is not None else None
        if value is not None:
            result.append(dict(value))
    if conflicts:
        raise MergeConflict(conflicts)
    return core.validate_batch(result) if result else []


def read(path):
    if Path(path).is_symlink():
        raise ValueError('공유 파일의 바로가기 대신 실제 파일을 선택하세요.')
    with Path(path).open('rb') as stream:
        raw = stream.read(FILE_LIMIT + 1)
    if len(raw) > FILE_LIMIT:
        raise ValueError('공유 파일은 16MB 이하만 열 수 있습니다.')
    bundle = portable.read_bundle(io.BytesIO(raw), allow_empty=True)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        if sum(i.file_size for i in archive.infolist()) > CONTENT_LIMIT:
            raise ValueError('공유 파일의 펼친 크기는 8MB까지입니다.')
    return raw, bundle


def pack(rows, keys, names):
    used = {row[f] for row in rows for f in portable.KEY_FIELDS if row[f]}
    if not used <= keys.keys():
        raise ValueError('공유할 키를 찾을 수 없습니다. 파일을 다시 열어주세요.')
    manifest = {'format': portable.FORMAT, 'schema': 1, 'connections': rows,
                'keys': [{'file': n, 'sha256': hashlib.sha256(keys[n]).hexdigest(), 'name': names[n]}
                         for n in sorted(used)]}
    raw = json.dumps(manifest, ensure_ascii=False, indent=2).encode('utf-8')
    if len(raw) + sum(len(keys[n]) for n in used) > CONTENT_LIMIT:
        raise ValueError('공유 파일의 펼친 크기는 8MB까지입니다.')
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('manifest.json', raw)
        for name in sorted(used):
            archive.writestr(name, keys[name])
    value = output.getvalue()
    if len(value) > FILE_LIMIT:
        raise ValueError('공유 파일은 16MB까지입니다.')
    return value


@contextmanager
def lease(path):
    # Retain the filename: OS handle ownership, never marker existence, is the lock.
    with open(str(path) + '.quick-connect.lock', 'a+b') as stream:
        stream.seek(0, 2)
        if stream.tell() == 0:
            stream.write(b'0')
            stream.flush()
        stream.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            if os.name == 'nt':
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


class Workspace:
    def __init__(self, store, *, restore=True):
        self.store = store
        self.cache = store.root / 'shared-workspace.json'
        self.path = None
        self.base = []
        self.draft = []
        self.include_keys = False
        self.applied = []  # Only this document's explicitly registered Moba rows.
        self.applied_target = None
        self.private_keys = []
        if restore and self.cache.exists():
            try:
                saved = json.loads(self.cache.read_text(encoding='utf-8'))
                self.path = Path(saved['path'])
                self.base = saved['base']
                self.draft = saved['draft']
                self.include_keys = saved['include_keys']
                self.applied = saved.get('applied', [])
                self.applied_target = saved.get('applied_target')
                self.private_keys = core.migrate_key_identities(saved.get('private_keys', []))
            except (ValueError, TypeError, KeyError):
                raise ValueError('공유 파일 작업 기록을 읽지 못했습니다. 기존 기록은 보존했습니다.') from None

    def remember(self, rows):
        if not self.path:
            return
        state = {'path': str(self.path), 'base': self.base, 'draft': rows,
                 'include_keys': self.include_keys, 'applied': self.applied,
                 'applied_target': self.applied_target, 'private_keys': self.private_keys}
        raw = json.dumps(state, ensure_ascii=False, indent=2).encode('utf-8')
        def needs_recovery(source):
            return any(core.key_paths.was_repaired(core.expand_key_path(row.get(field, '')))
                       for row in source for field in portable.KEY_FIELDS)
        originals = []
        if self.cache.exists() and needs_recovery(self.draft):
            originals.append(self.cache.read_bytes())
        if needs_recovery(rows):
            originals.append(raw)
        for original in dict.fromkeys(originals):
            backup = self.store.root / ('key-path-recovery-' + hashlib.sha256(original).hexdigest()[:24] + '.json')
            if backup.exists():
                if backup.is_symlink() or backup.read_bytes() != original:
                    raise ValueError('키 경로 복구 기록에 다른 파일이 있습니다. 기존 파일을 보존했습니다.')
            else:
                self.store._atomic(backup, original)
        self.store._atomic(self.cache, raw)
        self.draft = copy.deepcopy(rows)

    def open(self, path, *, accept_keys=False):
        path = Path(path).expanduser().absolute()
        _, bundle = read(path)
        if bundle.keys and not accept_keys:
            raise KeyReview(f'키 {len(bundle.keys)}개가 포함되어 있습니다. 이 PC에 가져올까요?')
        rows = portable.install_bundle(bundle, self.store)
        previous = (self.path, self.base, self.draft, self.include_keys, self.applied, self.applied_target, self.private_keys)
        self.path, self.base = path, copy.deepcopy(bundle.rows)
        self.include_keys, self.applied = bool(bundle.keys), []
        self.applied_target = None
        self.private_keys = []
        history = self.store.state.get('shared_applied', {}).get(core.path_identity(path), {})
        self.applied = copy.deepcopy(history.get('rows', []))
        self.applied_target = history.get('target')
        try:
            self.remember(rows)
        except Exception:
            self.path, self.base, self.draft, self.include_keys, self.applied, self.applied_target, self.private_keys = previous
            raise
        return rows

    def create(self, path):
        path = Path(path).expanduser().absolute()
        raw = pack([], {}, {})
        with path.open('xb') as output:
            output.write(raw)
            output.flush()
            os.fsync(output.fileno())
        return self.open(path)

    def wire(self, rows, *, skip_keys=()):
        rows = list(rows)
        packed, keys, names = [], {}, {}
        private = set(core.migrate_key_identities(self.private_keys))
        sources = [r for r in rows if str(r.get('host', '')).strip()]
        for row, source in zip(clean(rows), sources):
            item = dict(row)
            for field in portable.KEY_FIELDS:
                path = row[field]
                item[field] = ''
                excluded = bool(core.key_identity_aliases(source.get(field, '')) & private)
                if path and self.include_keys and not excluded and core.key_identity(path) not in skip_keys:
                    data = portable._read_key(path)
                    name = 'keys/' + hashlib.sha256(data).hexdigest() + '.key'
                    keys[name] = data
                    names[name] = portable.key_name(Path(path).name[:120])
                    item[field] = name
            packed.append(item)
        return packed, keys, names

    def sync(self, rows, *, choices=None, accept_keys=False, allow_empty=False, reviewed_hash=None, skip_keys=()):
        if not self.path:
            raise ValueError('공유 파일을 열거나 새로 만드세요.')
        # Keep invalid drafts too; never replace them with an automatic download.
        self.remember(rows)
        local, keys, names = self.wire(rows, skip_keys=skip_keys)
        with lease(self.path):
            before, remote = read(self.path)  # Missing or malformed never means empty.
            document_hash = hashlib.sha256(before).hexdigest()
            if reviewed_hash and reviewed_hash != document_hash:
                raise ValueError('비교 중 공유 파일이 다시 바뀌었습니다. 저장 버튼으로 다시 비교하세요.')
            new_keys = remote.keys.keys() - keys.keys()
            # Existing installed/base keys are already reviewed; newly received
            # material needs a manual save/review before installation or publication.
            known = {r[f] for r in self.base for f in portable.KEY_FIELDS if r[f]}
            if new_keys - known and not accept_keys:
                exc = KeyReview('다른 기기에서 새 키를 공유했습니다. 저장 버튼으로 확인하세요.')
                exc.document_hash = document_hash
                raise exc
            try:
                merged = merge(self.base, local, remote.rows, choices)
            except MergeConflict as exc:
                exc.document_hash = document_hash
                raise
            if not merged and self.base and not allow_empty:
                raise ValueError('모든 연결 삭제는 저장 버튼으로 확인하세요.')
            # Preserve existing shared key names as format metadata. They no
            # longer create local favorites or change the literal path input.
            all_keys, all_names = {**remote.keys, **keys}, {**names, **remote.names}
            proposed = pack(merged, all_keys, all_names)
            used_names = {r[f] for r in merged for f in portable.KEY_FIELDS if r[f]}
            alias_changed = any(all_names[n] != remote.names.get(n) for n in used_names)
            if merged != remote.rows or (bool(remote.keys) and not self.include_keys) or alias_changed:
                backup = self.store.root / 'shared-recovery.mobaquick.zip'
                self.store._atomic(backup, before)
                if read(self.path)[0] != before:
                    raise ValueError('저장 전 공유 파일이 바뀌었습니다. 다시 비교하세요.')
                fd, temporary = tempfile.mkstemp(prefix='.moba-shared-', dir=self.path.parent)
                try:
                    with os.fdopen(fd, 'wb') as stream:
                        stream.write(proposed)
                        stream.flush()
                        os.fsync(stream.fileno())
                    if read(self.path)[0] != before:
                        raise ValueError('저장 전 공유 파일이 바뀌었습니다. 다시 비교하세요.')
                    os.replace(temporary, self.path)
                    if read(self.path)[0] != proposed:
                        raise ValueError('공유 파일 저장을 확인하지 못했습니다. 복구 사본을 보존했습니다.')
                finally:
                    if os.path.exists(temporary):
                        os.unlink(temporary)
            used = {r[f] for r in merged for f in portable.KEY_FIELDS if r[f]}
            bundle = portable.Bundle(merged, {k: all_keys[k] for k in used},
                                     {k: all_names[k] for k in used},
                                     hashlib.sha256(json.dumps(merged, sort_keys=True).encode()).hexdigest()[:24])
            localized = portable.install_bundle(bundle, self.store)
            # A keyless shared file never erases this PC's private key selection.
            previous = {identity(r): r for r in clean(rows)}
            for row in localized:
                old = previous.get(identity(row))
                if old:
                    for field in portable.KEY_FIELDS:
                        if not row[field]:
                            row[field] = old[field]
            old_base = self.base
            self.base = copy.deepcopy(merged)
            try:
                templates = [r for r in rows if not r.get('host') and not r.get('name')]
                self.remember(localized + templates)
            except Exception:
                self.base = old_base
                raise
            return localized
