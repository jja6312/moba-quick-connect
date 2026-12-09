"""Quoted/aliased paths and explicitly reviewed missing-key metadata."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import core
import portable
import shared_file
import integration


def row(**changes):
    return {**core.new_row(core.DEFAULTS), 'host': '192.0.2.19', **changes}


class KeyPathReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.key = self.root/'한글 키.pem'
        self.key.write_bytes(b'SYNTHETIC KEY')

    def tearDown(self):
        self.tmp.cleanup()

    def test_quoted_existing_path_and_environment_reference_are_real_paths(self):
        with patch.dict(os.environ, {'QC_TEST_KEYS': str(self.root)}):
            for value in ('"' + str(self.key) + '"', "'" + str(self.key) + "'", '%QC_TEST_KEYS%/' + self.key.name):
                self.assertEqual(Path(core.normalize(row(key_path=value), check_keys=True)['key_path']), self.key)

    def test_unique_alias_resolves_but_typed_path_and_ambiguous_alias_do_not_guess(self):
        store = core.Store(self.root/'pc')
        store.add_favorite_key(self.key, '운영 키')
        self.assertEqual(store.resolve_key_input('운영 키'), str(self.key))
        explicit = self.root/'different.pem'
        self.assertEqual(store.resolve_key_input('"'+str(explicit)+'"'), str(explicit))
        other = self.root/'other.pem'; other.touch()
        store.add_favorite_key(other, '운영 키')
        self.assertEqual(store.resolve_key_input('운영 키'), '운영 키')

    def test_main_and_hidden_bastion_report_actual_path_without_opening_keys(self):
        missing = self.root/'missing-gateway.pem'
        with patch.object(Path, 'open', side_effect=AssertionError('metadata check opened a key')):
            issues = core.missing_key_files([row(key_path=str(self.key), bastion_host='192.0.2.20', bastion_key_path=str(missing))])
        self.assertEqual([(i['field'], i['path']) for i in issues], [('bastion_key_path', str(missing))])

    def test_approval_allows_only_the_reviewed_path_and_keeps_format_validation(self):
        first = str(self.root/'missing.pem'); second = str(self.root/'other-missing.pem')
        approved = {core.key_identity(first)}
        self.assertEqual(core.normalize(row(key_path=first), check_keys=True, allow_missing_keys=approved)['key_path'], first)
        with self.assertRaisesRegex(ValueError, 'other-missing'):
            core.normalize(row(key_path=first, bastion_host='192.0.2.20', bastion_key_path=second), check_keys=True, allow_missing_keys=approved)
        with self.assertRaises(ValueError):
            core.normalize(row(key_path=first, port='0'), check_keys=True, allow_missing_keys=approved)

    def test_reviewed_shared_save_keeps_local_path_and_omits_unavailable_bytes(self):
        store = core.Store(self.root/'pc'); workspace = shared_file.Workspace(store)
        document = self.root/'connections.zip'; workspace.create(document); workspace.include_keys = True
        missing = str(self.root/'missing.pem'); source = row(key_path=missing)
        localized = workspace.sync([source], skip_keys={core.key_identity(missing)})
        self.assertEqual(localized[0]['key_path'], missing)
        self.assertEqual(shared_file.read(document)[1].keys, {})
        restored = shared_file.Workspace(store)
        self.assertEqual(restored.draft[0]['key_path'], missing)

    def test_bundle_can_continue_with_reviewed_missing_key_without_mutating_input(self):
        missing = str(self.root/'missing.pem'); source = row(key_path=missing)
        target = self.root/'export.zip'
        portable.export_bundle(target, [source], allow_missing_keys={core.key_identity(missing)})
        bundle = portable.read_bundle(target)
        self.assertEqual(bundle.keys, {})
        self.assertEqual(bundle.rows[0]['key_path'], '')
        self.assertEqual(source['key_path'], missing)

    def test_reviewed_missing_key_reaches_native_record_without_second_block(self):
        missing = str(self.root/'missing.pem'); source = core.normalize(row(key_path=missing))
        ini = self.root/'Moba.ini'; ini.write_bytes(b'[Misc]\nKeep=1\n')
        target = integration.Target('MobaXterm.exe', str(ini), str(ini))
        running = []
        with patch.object(integration, 'matching_pids', side_effect=lambda _: running), patch.object(integration, 'restart', side_effect=lambda _: running.append(1)):
            result = integration.register(target, [source], self.root/'pc', allow_missing_keys={core.key_identity(missing)})
        self.assertTrue(result['active_view_verified'])
        record = next(iter(integration.bookmark_records(ini.read_bytes()).values()))
        self.assertTrue(integration.same_connection(record, source))
