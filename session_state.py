"""Device-local Moba registration choices; shared connections stay untouched."""
import copy
import json

import core


def identity(row):
    row = core.normalize(row)
    return (row['folder'].casefold(), row['name'].casefold())


def disabled(store, document):
    return {tuple(pair) for pair in store.state.get('moba_disabled', {}).get(core.path_identity(document), [])}


def save_disabled(store, document, values):
    before = copy.deepcopy(store.state.get('moba_disabled', {}))
    store.state.setdefault('moba_disabled', {})[core.path_identity(document)] = sorted(values)
    try:
        store.save()
    except Exception:
        store.state['moba_disabled'] = before
        raise


def applied_disabled(store, document):
    """Last successfully applied choices; old versions applied toggles at once."""
    saved = store.state.get('moba_applied_disabled', {})
    key = core.path_identity(document)
    return {tuple(pair) for pair in saved[key]} if key in saved else disabled(store, document)


def _save_choices(store, document, values, applied):
    fields = ('moba_disabled', 'moba_applied_disabled')
    before = {field: copy.deepcopy(store.state.get(field)) for field in fields}
    key = core.path_identity(document)
    for field, choice in zip(fields, (values, applied)):
        store.state.setdefault(field, {})[key] = sorted(choice)
    try:
        store.save()
    except Exception:
        for field, value in before.items():
            if value is None:
                store.state.pop(field, None)
            else:
                store.state[field] = value
        raise


def stage_disabled(store, document, values, *, renames=None):
    applied = applied_disabled(store, document)
    if renames:
        applied = {renames.get(key, key) for key in applied}
    _save_choices(store, document, values, applied)


def mark_applied(store, document, *, skipped=()):
    desired = disabled(store, document)
    # A skipped reactivation still needs its restore/open on a later apply.
    applied = desired | (applied_disabled(store, document) & set(skipped))
    _save_choices(store, document, desired, applied)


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
            previous[key] = row
            desired.pop(key, None)
    desired = {key: row for key, row in desired.items() if key not in updated}
    return list(desired.values()), list(previous.values()), updated


def snapshot_name(target, row):
    import hashlib
    value = [core.path_identity(target.ini), core.path_identity(target.session_file), *identity(row)]
    return hashlib.sha256(json.dumps(value, ensure_ascii=False).encode()).hexdigest() + '.record'
