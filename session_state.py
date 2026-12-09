"""Device-local Moba registration choices; shared connections stay untouched."""
import copy
import json

import core


def identity(row):
    row = core.normalize(row)
    return (row['folder'].casefold(), row['name'].casefold())


def disabled(store, document):
    return {tuple(pair) for pair in store.state.get('moba_disabled', {}).get(core.key_identity(document), [])}


def save_disabled(store, document, values):
    before = copy.deepcopy(store.state.get('moba_disabled', {}))
    store.state.setdefault('moba_disabled', {})[core.key_identity(document)] = sorted(values)
    try:
        store.save()
    except Exception:
        store.state['moba_disabled'] = before
        raise


def plan(applied, selected, excluded, *, enable):
    """Only selected sessions change; unrelated unregistered rows aren't added."""
    chosen = {identity(row): row for row in selected}
    previous = {identity(row): row for row in applied}
    desired = dict(previous)
    updated = set(excluded)
    for key, row in chosen.items():
        if enable:
            updated.discard(key)
            desired[key] = row
        else:
            updated.add(key)
            # Explicitly selected imported sessions may not be managed yet.
            previous.setdefault(key, row)
            desired.pop(key, None)
    desired = {key: row for key, row in desired.items() if key not in updated}
    return list(desired.values()), list(previous.values()), updated


def snapshot_name(target, row):
    import hashlib
    value = [core.key_identity(target.ini), core.key_identity(target.session_file), *identity(row)]
    return hashlib.sha256(json.dumps(value, ensure_ascii=False).encode()).hexdigest() + '.record'
