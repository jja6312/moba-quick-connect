"""Read saved Moba sessions and prepare a reviewed, device-local import.

Only selected SSH/RDP connection fields are retained. Credentials and key file
contents are never read or copied. This module never writes a Moba file.
"""
from dataclasses import dataclass
import hashlib
import ipaddress
import ntpath
import os
from pathlib import Path
import re

import core
import integration

FILE_LIMIT = 16 * 1024 * 1024
TOTAL_LIMIT = 64 * 1024 * 1024


def bounded_read(path):
    with Path(path).open('rb') as stream:
        raw = stream.read(FILE_LIMIT + 1)
    if len(raw) > FILE_LIMIT:
        raise ValueError('Moba 세션 파일은 각각 16MB 이하만 가져올 수 있습니다.')
    return raw


def parse_bytes(raw):
    if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
        try:
            return b'\xef\xbb\xbf' + raw.decode('utf-16').encode('utf-8')
        except UnicodeError:
            raise ValueError('Moba 세션 파일의 문자 인코딩을 확인하세요.') from None
    return raw


def absolute_reference(value, base):
    value = str(value).strip().strip('"')
    if not value:
        return ''
    profile = re.match(r'^_ProfileDir_[\\/](.*)', value, re.I)
    if profile:
        root = os.environ.get('USERPROFILE')
        if not root:
            raise ValueError('사용자 폴더의 키 경로를 확인할 수 없습니다.')
        value = ntpath.join(root, profile[1])
    value = integration.expand_moba_dirs(value)
    if os.name != 'nt' and Path(value).is_absolute():
        value = value.replace('\\', os.sep)
    if '://' in value:
        raise ValueError('외부 주소의 공유 세션은 내려받은 파일을 직접 선택하세요.')
    if ntpath.isabs(value) or Path(value).is_absolute():
        return value
    return str((Path(base) / value.replace('\\', os.sep)).absolute())


@dataclass
class Snapshot:
    rows: list
    sources: dict
    skipped: int

    def verify(self):
        for path, digest in self.sources.items():
            if hashlib.sha256(bounded_read(path)).hexdigest() != digest:
                raise ValueError('비교 중 Moba 세션 파일이 변경됐습니다. 다시 가져오세요.')


def read_snapshot(path):
    """Read personal bookmarks and each configured local shared view once."""
    root = Path(path).expanduser().absolute()
    first = bounded_read(root)
    raw = parse_bytes(first)
    paths = [root]
    for section, _, _ in integration.sections(raw):
        if re.fullmatch(r'SharedSessions\d+', section, re.I):
            values = {k.casefold(): v for k, v in integration.section_values(raw, section).items()}
            if values.get('backendproto', '0') not in ('', '0'):
                raise ValueError('외부 주소의 공유 세션은 내려받은 파일을 직접 선택하세요.')
            if values.get('filepath'):
                paths.append(Path(absolute_reference(values['filepath'], root.parent)))
    rows, sources, seen_paths, total, skipped = [], {}, set(), 0, 0
    if len(paths) > 65:
        raise ValueError('공유 세션 파일은 한 번에 64개까지 가져올 수 있습니다.')
    for source in paths:
        key = core.path_identity(source)
        if key in seen_paths:
            continue
        seen_paths.add(key)
        original = first if source == root else bounded_read(source)
        total += len(original)
        if total > TOTAL_LIMIT:
            raise ValueError('Moba 세션 파일 합계가 64MB를 넘습니다.')
        sources[source] = hashlib.sha256(original).hexdigest()
        data = parse_bytes(original)
        for section, start, end in integration.sections(data):
            if not re.fullmatch(r'Bookmarks(?:_\d+)?', section, re.I):
                continue
            values = {k.casefold(): v for k, v in integration.section_values(data, section).items()}
            folder = values.get('subrep', '')
            for line in data[start:end].splitlines()[1:]:
                if line.startswith((b';', b'#')) or b'=#' not in line:
                    continue
                title, record = line.split(b'=', 1)
                name = integration.decode(title).strip()
                try:
                    parts = record.split(b'#')
                    if len(parts) < 3:
                        raise ValueError('세션 레코드가 불완전합니다.')
                    fields = [integration.decode(value) for value in parts[2].split(b'%')]
                    kind = fields[0]
                    if kind not in ('0', '4'):
                        skipped += 1
                        continue
                    if len(fields) < (16 if kind == '0' else 19):
                        raise ValueError('SSH/RDP 세션 필드가 불완전합니다.')
                    row = {f: '' for f in core.FIELDS}
                    row.update(name=name, folder=folder, protocol='SSH' if kind == '0' else 'RDP',
                               host=fields[1], port=fields[2], user=fields[3])
                    if kind == '0':
                        row.update(key_path=fields[14], bastion_host=fields[8], bastion_port=fields[9],
                                   bastion_user=fields[10], bastion_key_path=fields[15])
                    else:
                        row.update(bastion_host=fields[13], bastion_port=fields[14],
                                   bastion_user=fields[15], bastion_key_path=fields[18])
                    for f in ('key_path', 'bastion_key_path'):
                        row[f] = absolute_reference(row[f], source.parent)
                    rows.append(core.normalize(row))
                except (ValueError, IndexError) as exc:
                    raise ValueError(f'{name}: 가져올 수 없습니다. {exc}') from None
                if len(rows) > 2000:
                    raise ValueError('Moba 연결은 한 번에 2,000개까지 가져올 수 있습니다.')
    if not rows:
        raise ValueError('가져올 SSH/RDP 세션이 없습니다. 현재 목록은 유지됩니다.')
    result = Snapshot(rows, sources, skipped)
    result.verify()
    return result


def host_identity(value):
    value = str(value).strip().strip('[]')
    try:
        return ipaddress.ip_address(value).compressed
    except ValueError:
        return value.casefold().rstrip('.')


def key_filename(row):
    return ntpath.basename(str(row.get('key_path', '')).strip().replace('/', '\\')).casefold()


def same_endpoint(a, b):
    # User decision: both IP AND actual key filename must match. Never infer
    # equality from a friendly key alias or read/hash a private key to compare it.
    return host_identity(a['host']) == host_identity(b['host']) and key_filename(a) == key_filename(b)


def identity(row):
    return row['folder'].casefold(), row['name'].casefold()


def unique_row(row, rows):
    result = dict(row)
    existing = {identity(r) for r in rows}
    index = 2
    while identity(result) in existing:
        suffix = f' (Moba {index})'
        result['name'] = row['name'][:1024-len(suffix)] + suffix
        index += 1
    return result


class ImportCancelled(Exception):
    pass


def plan_import(existing, incoming, mode, resolve=None):
    """resolve(incoming, [(result_index, existing_row), ...]) -> action, index.

    Keep skips the incoming record; replace replaces one chosen record; both
    appends without changing previous records and disambiguates a name if needed.
    No decision is applied outside this in-memory plan until all rows succeed.
    """
    if mode not in ('replace', 'missing'):
        raise ValueError('가져오기 방식을 선택하세요.')
    incoming = [core.normalize(r) for r in incoming]
    if not incoming or len(incoming) > 2000:
        raise ValueError('가져올 연결은 1~2,000개여야 합니다.')
    result = [] if mode == 'replace' else (core.validate_batch(existing) if existing else [])
    for row in incoming:
        matches = [(i, dict(old)) for i, old in enumerate(result)
                   if same_endpoint(row, old) or identity(row) == identity(old)]
        if not matches:
            result.append(dict(row))
            continue
        if mode == 'replace':
            # Distinct Moba sources may use the same folder/name. Preserve every
            # imported session rather than silently dropping one from the file.
            result.append(unique_row(row, result))
            continue
        if resolve is None:
            raise ValueError('겹치는 연결을 확인하고 가져오기 방식을 선택하세요.')
        action, selected = resolve(dict(row), matches)
        if action == 'cancel':
            raise ImportCancelled()
        if action == 'keep':
            continue
        if action == 'both':
            result.append(unique_row(row, result))
        elif action == 'replace' and selected in {i for i, _ in matches}:
            others = result[:selected] + result[selected+1:]
            result[selected] = unique_row(row, others)
        else:
            raise ValueError('겹치는 연결의 처리 방법을 확인하세요.')
        if len(result) > 2000:
            raise ValueError('가져온 뒤 연결 개수가 2,000개를 넘습니다.')
    if len(result) > 2000:
        raise ValueError('가져온 뒤 연결 개수가 2,000개를 넘습니다.')
    return core.validate_batch(result)
