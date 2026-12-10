import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import core
import integration
import portable
import shared_file as shared


def row(name='server', **values):
    return core.normalize({**core.new_row(core.DEFAULTS), 'name': name, 'host': '192.0.2.10', **values})


class SharedFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.path = self.root / 'Connections.mobaquick.zip'
        self.store = core.Store(self.root / 'pc')
        self.workspace = shared.Workspace(self.store)
        self.workspace.create(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def remote(self, rows, keys=None, names=None):
        self.path.write_bytes(shared.pack(rows, keys or {}, names or {}))

    def test_empty_foldterm_document_and_create_never_overwrites(self):
        self.assertEqual(shared.read(self.path)[1].rows, [])
        original = self.path.read_bytes()
        with self.assertRaises(FileExistsError):
            self.workspace.create(self.path)
        self.assertEqual(original, self.path.read_bytes())
        self.assertEqual(portable.install_bundle(portable.read_bundle(self.path, allow_empty=True), self.store), [])

    def test_create_edit_delete_and_restart_remembers_binding(self):
        self.workspace.sync([row()])
        self.assertEqual(shared.read(self.path)[1].rows[0]['host'], '192.0.2.10')
        self.workspace.sync([row(host='192.0.2.11')])
        restored = shared.Workspace(core.Store(self.store.root))
        self.assertEqual(restored.draft[0]['host'], '192.0.2.11')
        self.assertEqual(restored.path, self.path)
        with self.assertRaises(ValueError):
            restored.sync([])
        self.assertEqual(len(shared.read(self.path)[1].rows), 1)
        restored.sync([], allow_empty=True)
        self.assertEqual(shared.read(self.path)[1].rows, [])

    def test_two_devices_merge_independent_fields_additions_and_deletion(self):
        a, b = row(), row('second')
        self.workspace.sync([a, b])
        phone = shared.Workspace(core.Store(self.root / 'phone'))
        phone.open(self.path)
        phone.sync([{**a, 'user': 'phone'}, row('new')])
        result = self.workspace.sync([{**a, 'port': '2222'}, b])
        self.assertEqual({r['name'] for r in result}, {'server', 'new'})
        merged = next(r for r in result if r['name'] == 'server')
        self.assertEqual((merged['user'], merged['port']), ('phone', '2222'))

    def test_conflict_preserves_both_drafts_and_resolves_with_other_fields(self):
        a = row()
        self.workspace.sync([a])
        self.remote([{**a, 'host': '192.0.2.12', 'port': '2222'}])
        before = self.path.read_bytes()
        local = [{**a, 'host': '192.0.2.13', 'user': 'pc'}]
        with self.assertRaises(shared.MergeConflict) as caught:
            self.workspace.sync(local)
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(shared.Workspace(self.store).draft, local)
        result = self.workspace.sync(local, choices={shared.identity(a): 'remote'},
                                     reviewed_hash=caught.exception.document_hash)
        self.assertEqual((result[0]['host'], result[0]['user'], result[0]['port']), ('192.0.2.12', 'pc', '2222'))

    def test_changed_after_review_requires_fresh_choice(self):
        a = row()
        self.workspace.sync([a])
        self.remote([{**a, 'host': '192.0.2.12'}])
        with self.assertRaises(shared.MergeConflict) as caught:
            self.workspace.sync([{**a, 'host': '192.0.2.13'}])
        self.remote([{**a, 'host': '192.0.2.14'}])
        with self.assertRaisesRegex(ValueError, '다시 바뀌었'):
            self.workspace.sync([{**a, 'host': '192.0.2.13'}], choices={shared.identity(a): 'remote'},
                                reviewed_hash=caught.exception.document_hash)

    def test_delete_versus_edit_conflict_can_keep_delete(self):
        a = row()
        self.workspace.sync([a, row('other')])
        self.remote([{**a, 'host': '192.0.2.12'}, row('other')])
        with self.assertRaises(shared.MergeConflict):
            self.workspace.sync([row('other')])
        result = self.workspace.sync([row('other')], choices={shared.identity(a): 'local'})
        self.assertEqual([r['name'] for r in result], ['other'])

    def test_keyless_shared_file_preserves_local_key_and_never_reads_it(self):
        missing = str(self.root / 'not-hydrated.key')
        a = row(key_path=missing)
        with patch.object(portable, '_read_key', side_effect=AssertionError('key must stay private')):
            result = self.workspace.sync([a])
        self.assertEqual(result[0]['key_path'], missing)
        self.assertEqual(shared.read(self.path)[1].keys, {})
        self.assertEqual(shared.read(self.path)[1].rows[0]['key_path'], '')
        self.remote([{**row(), 'user': 'phone'}])
        result = self.workspace.sync(result)
        self.assertEqual((result[0]['user'], result[0]['key_path']), ('phone', missing))

    def test_explicit_key_sharing_is_compatible_and_references_content_hash(self):
        key = self.root / 'only local.key'
        key.write_bytes(b'SYNTHETIC PRIVATE KEY')
        self.workspace.include_keys = True
        result = self.workspace.sync([row(key_path=str(key), bastion_host='198.51.100.3',
                                          bastion_key_path=str(key))])
        bundle = portable.read_bundle(self.path)
        self.assertEqual(len(bundle.keys), 1)
        self.assertEqual(list(bundle.names.values()), [key.name])
        self.assertNotIn(str(self.root), json.dumps(bundle.rows))
        phone = shared.Workspace(core.Store(self.root / 'phone'))
        with self.assertRaises(shared.KeyReview):
            phone.open(self.path)
        phone_rows = phone.open(self.path, accept_keys=True)
        self.assertEqual(Path(phone_rows[0]['key_path']).read_bytes(), key.read_bytes())
        self.assertEqual(self.workspace.sync(result), result)

    def test_new_remote_key_requires_review_before_copy_or_publication(self):
        self.workspace.sync([row()])
        data = b'SYNTHETIC NEW PHONE KEY'
        name = 'keys/' + hashlib.sha256(data).hexdigest() + '.key'
        self.remote([{**row(), 'key_path': name}], {name: data}, {name: 'phone key'})
        before = self.path.read_bytes()
        with self.assertRaises(shared.KeyReview):
            self.workspace.sync([row()])
        self.assertEqual(before, self.path.read_bytes())
        self.assertNotIn('favorite_keys',self.store.state)
        self.workspace.include_keys = True
        result = self.workspace.sync([row()], accept_keys=True)
        self.assertEqual(Path(result[0]['key_path']).read_bytes(), data)

    def test_legacy_shared_key_label_is_format_metadata_and_survives_edits(self):
        data = b'SYNTHETIC LEGACY KEY'
        name = 'keys/' + hashlib.sha256(data).hexdigest() + '.key'
        self.remote([{**row(), 'key_path': name}], {name: data}, {name: 'Old favorite label'})
        rows = self.workspace.open(self.path, accept_keys=True)
        self.assertTrue(Path(rows[0]['key_path']).is_file())
        self.workspace.sync([{**rows[0], 'user': 'edited'}])
        bundle = portable.read_bundle(self.path)
        self.assertEqual(bundle.names[name], 'Old favorite label')
        self.assertNotIn('favorite_keys', self.store.state)

    def test_missing_corrupt_or_unsupported_remote_never_replaced_by_draft(self):
        self.workspace.sync([row()])
        self.path.unlink()
        with self.assertRaises(OSError):
            self.workspace.sync([row(user='pc')])
        self.assertFalse(self.path.exists())
        self.path.write_bytes(b'BROKEN ZIP')
        with self.assertRaises(ValueError):
            self.workspace.sync([row(user='pc')])
        self.assertEqual(self.path.read_bytes(), b'BROKEN ZIP')

    def test_invalid_partial_edit_is_kept_across_restart_without_remote_change(self):
        self.workspace.sync([row()])
        original = self.path.read_bytes()
        draft = [row(), {**core.new_row(core.DEFAULTS), 'name': 'in progress'}]
        with self.assertRaises(ValueError):
            self.workspace.sync(draft)
        self.assertEqual(shared.Workspace(self.store).draft, draft)
        self.assertEqual(original, self.path.read_bytes())

    def test_backup_failure_and_race_preserve_remote(self):
        self.workspace.sync([row()])
        original = self.path.read_bytes()
        atomic = self.store._atomic
        def failed_backup(path, data):
            if path.name == 'shared-recovery.mobaquick.zip':
                raise OSError('backup denied')
            atomic(path, data)
        with patch.object(self.store, '_atomic', side_effect=failed_backup):
            with self.assertRaises(OSError):
                self.workspace.sync([row(user='pc')])
        self.assertEqual(self.path.read_bytes(), original)
        def racing_backup(path, data):
            atomic(path, data)
            if path.name == 'shared-recovery.mobaquick.zip':
                self.remote([row(user='phone')])
        with patch.object(self.store, '_atomic', side_effect=racing_backup):
            with self.assertRaisesRegex(ValueError, '바뀌었'):
                self.workspace.sync([row(user='pc')])
        self.assertEqual(shared.read(self.path)[1].rows[0]['user'], 'phone')
        self.assertEqual((self.store.root / 'shared-recovery.mobaquick.zip').read_bytes(), original)

    def test_shared_size_limit_matches_foldterm_before_publication(self):
        self.workspace.sync([row()])
        before = self.path.read_bytes()
        with patch.object(shared, 'CONTENT_LIMIT', 16):
            with self.assertRaises(ValueError):
                self.workspace.sync([row(user='new')])
        self.assertEqual(self.path.read_bytes(), before)

    def test_two_cooperating_writers_cannot_overlap(self):
        with shared.lease(self.path):
            with self.assertRaises(OSError):
                with shared.lease(self.path):
                    self.fail('lease overlapped')
        with shared.lease(self.path):
            pass

    def test_managed_moba_update_delete_preserves_unrelated_bytes(self):
        a, b, other = row(), row('remove'), row('unrelated')
        raw = core.export_bytes([a, b, other]) + b'\r\n[Settings]\r\nkeep=original\r\n'
        result, count = integration.reconcile_bookmarks(raw, [{**a, 'host': '192.0.2.12'}], [a, b])
        self.assertGreater(count, 0)
        self.assertIn(core.session_line(other).encode('cp949'), result)
        self.assertIn(b'keep=original', result)
        self.assertNotIn(b'remove=#', result)
        self.assertIn(b'192.0.2.12', result)

    def test_external_moba_edit_blocks_managed_overwrite(self):
        a = row()
        raw = core.export_bytes([{**a, 'host': '192.0.2.33'}])
        with self.assertRaisesRegex(ValueError, 'MobaXterm에서도'):
            integration.reconcile_bookmarks(raw, [{**a, 'host': '192.0.2.12'}], [a])
        with self.assertRaises(ValueError):
            integration.reconcile_bookmarks(raw, [], [a])

    def test_empty_document_can_delete_only_previously_managed_moba_rows(self):
        a, other = row(), row('unrelated')
        result, count = integration.reconcile_bookmarks(core.export_bytes([a, other]), [], [a])
        self.assertEqual(count, 1)
        self.assertNotIn(b'\nserver=#', result)
        self.assertIn(b'unrelated=#', result)
