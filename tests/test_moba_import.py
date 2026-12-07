import copy
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import core
import integration
import moba_import as importer
import shared_file


def row(name='server', **values):
    return core.normalize({**core.new_row(core.DEFAULTS), 'name': name, 'host': '192.0.2.10',
                           'key_path': r'C:\keys\project.pem', **values})


class ImportParserTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.path = self.root / 'MobaXterm.ini'

    def tearDown(self):
        self.tmp.cleanup()

    def test_personal_ssh_and_rdp_bastion_keep_all_eleven_fields_without_credentials(self):
        rows = [row(user='operator', port='2222', folder='customer\\prod', bastion_host='198.51.100.1',
                    bastion_user='jump', bastion_port='2200', bastion_key_path=r'C:\keys\jump.ppk'),
                row('desktop', protocol='RDP', user='Administrator', port='3390',
                    bastion_host='198.51.100.2', bastion_key_path=r'C:\keys\rdp-jump.ppk')]
        before = core.export_bytes(rows) + b'[Credentials]\nPrivate=SYNTHETIC PASSWORD MUST NOT EXPORT\n'
        self.path.write_bytes(before)
        with patch.object(Path, 'write_bytes', side_effect=AssertionError('source must stay read-only')):
            result = importer.read_snapshot(self.path)
        self.assertEqual(result.rows, rows)
        self.assertTrue(all(set(r) == set(core.FIELDS) for r in result.rows))
        self.assertNotIn('PASSWORD', str(result.rows))
        self.assertEqual(self.path.read_bytes(), before)

    def test_multiple_shared_views_and_relative_key_paths(self):
        share = self.root / 'shared'; share.mkdir()
        a = row('personal', key_path='keys\\a.pem')
        b = row('shared', key_path='relative/b.pem')
        (share / 'connections.mxtsessions').write_bytes(core.export_bytes([b]))
        self.path.write_bytes(core.export_bytes([a]) +
            b'[SharedSessions0]\nFilePath=shared/connections.mxtsessions\n[SharedSessions1]\nFilePath=shared/connections.mxtsessions\n')
        result = importer.read_snapshot(self.path)
        self.assertEqual(len(result.sources), 2)
        self.assertEqual(len(result.rows), 2)
        self.assertEqual(Path(result.rows[0]['key_path']), self.root / 'keys/a.pem')
        self.assertEqual(Path(result.rows[1]['key_path']), share / 'relative/b.pem')
        # No key file is needed or read when importing the connection metadata.
        self.assertFalse((self.root / 'keys/a.pem').exists())

    def test_unicode_bom_utf16_and_cp949_are_read_without_rewriting(self):
        expected = row('한글 연결', folder='고객사')
        text = core.render_sessions([expected])
        for raw in (b'\xef\xbb\xbf' + text.encode(), text.encode('utf-16'), text.encode('cp949')):
            self.path.write_bytes(raw)
            with patch.object(integration.locale, 'getencoding', return_value='cp949'):
                self.assertEqual(importer.read_snapshot(self.path).rows, [expected])
            self.assertEqual(self.path.read_bytes(), raw)

    def test_snapshot_changes_and_missing_shared_files_block_partial_import(self):
        self.path.write_bytes(core.export_bytes([row()]))
        result = importer.read_snapshot(self.path)
        self.path.write_bytes(core.export_bytes([row(user='changed')]))
        with self.assertRaisesRegex(ValueError, '변경'):
            result.verify()
        self.path.write_bytes(core.export_bytes([row()]) + b'[SharedSessions0]\nFilePath=missing.mxtsessions\n')
        with self.assertRaises(OSError):
            importer.read_snapshot(self.path)

    def test_unsupported_protocols_are_counted_and_malformed_ssh_stops_import(self):
        self.path.write_bytes(core.export_bytes([row()]) + b'ftp=#109#1%example.invalid%21%user#font\n')
        result = importer.read_snapshot(self.path)
        self.assertEqual(result.skipped, 1)
        self.path.write_bytes(core.export_bytes([row()]) + b'broken=#109#0%short\n')
        with self.assertRaisesRegex(ValueError, '불완전'):
            importer.read_snapshot(self.path)

    def test_empty_and_oversized_documents_do_not_mean_delete_everything(self):
        self.path.write_bytes(b'[Bookmarks]\nSubRep=\nImgNum=41\n')
        with self.assertRaisesRegex(ValueError, '없습니다'):
            importer.read_snapshot(self.path)
        self.path.write_bytes(core.export_bytes([row()]))
        with patch.object(importer, 'FILE_LIMIT', 8), self.assertRaises(ValueError):
            importer.read_snapshot(self.path)

    def test_profile_dir_reference_resolves_only_into_device_path(self):
        with patch.dict(os.environ, {'USERPROFILE': r'C:\SyntheticProfile'}):
            value = importer.absolute_reference('_ProfileDir_\\keys\\prod.pem', self.root)
            self.assertEqual(value, r'C:\SyntheticProfile\keys\prod.pem')

    def test_live_read_discovery_supports_multiple_views_without_write_validation(self):
        records = [(1, 'MobaXterm.exe', str(self.path)), (2, 'MobaXterm.exe', str(self.root/'other.ini'))]
        with patch.object(integration, 'running_moba', return_value=records), patch.object(integration, 'describe_target', side_effect=AssertionError('must not inspect writer state')):
            self.assertEqual(integration.find_import_ini(preferred_pid=1), self.path)
            with self.assertRaisesRegex(ValueError, '여러'):
                integration.find_import_ini()


class ImportPlanTests(unittest.TestCase):
    def test_overwrite_replaces_current_list_and_keeps_source_rows_unchanged(self):
        before, incoming = [row('old')], [row('from Moba')]
        self.assertEqual(importer.plan_import(before, incoming, 'replace'), incoming)
        self.assertEqual(before, [row('old')])

    def test_only_both_ip_and_filename_match_regardless_of_key_directory(self):
        existing = [row()]
        called = []
        def choose(new, matches):
            called.append(matches)
            return 'keep', None
        candidate = row('other name', key_path='D:/another/project.PEM')
        self.assertEqual(importer.plan_import(existing, [candidate], 'missing', choose), existing)
        self.assertEqual(len(called), 1)
        for candidate in (row('different key', key_path='D:/keys/other.pem'), row('different ip', host='192.0.2.11')):
            importer.plan_import(existing, [candidate], 'missing', lambda *_: self.fail('only one field matches'))

    def test_ipv6_spellings_and_keyless_sessions_compare_by_address(self):
        self.assertTrue(importer.same_endpoint(row(host='2001:db8::1'), row(host='2001:0db8:0:0:0:0:0:1')))
        self.assertTrue(importer.same_endpoint(row(key_path=''), row(key_path='')))
        self.assertFalse(importer.same_endpoint(row(key_path=''), row()))

    def test_same_display_alias_is_not_used_to_infer_key_filename(self):
        self.assertFalse(importer.same_endpoint(row(key_path=r'C:\a\first.key'), row(key_path=r'D:\b\second.key')))

    def test_replace_one_of_multiple_matches_leaves_other_connections_untouched(self):
        a, b, other = row('first'), row('second', port='2200'), row('unrelated', host='192.0.2.99')
        result = importer.plan_import([a, b, other], [row('Moba', user='new')], 'missing', lambda *_: ('replace', 1))
        self.assertEqual(result, [a, row('Moba', user='new'), other])

    def test_keep_both_resolves_name_collision_without_overwrite(self):
        a = row()
        result = importer.plan_import([a], [row(user='new')], 'missing', lambda *_: ('both', None))
        self.assertEqual(result[0], a)
        self.assertEqual(result[1]['name'], 'server (Moba 2)')

    def test_same_name_but_new_endpoint_still_requires_explicit_resolution(self):
        with self.assertRaisesRegex(ValueError, '겹치는'):
            importer.plan_import([row()], [row(host='192.0.2.20')], 'missing')

    def test_cancelling_later_conflict_does_not_modify_previous_input(self):
        before = [row()]
        original = copy.deepcopy(before)
        incoming = [row('new', host='192.0.2.30'), row('duplicate')]
        with self.assertRaises(importer.ImportCancelled):
            importer.plan_import(before, incoming, 'missing', lambda *_: ('cancel', None))
        self.assertEqual(before, original)

    def test_result_limit_includes_non_conflicting_additions(self):
        before = [row(str(i), host=f'host-{i}.example', key_path='') for i in range(2000)]
        with self.assertRaisesRegex(ValueError, '2,000'):
            importer.plan_import(before, [row('added')], 'missing')

    def test_imported_key_exclusion_survives_restart_and_preserves_existing_shared_keys(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            first, new = root/'existing.pem', root/'new.pem'
            first.write_bytes(b'SYNTHETIC SHARED KEY')
            store = core.Store(root/'pc')
            ws = shared_file.Workspace(store)
            file = root/'Connections.mobaquick.zip';ws.create(file)
            ws.include_keys = True
            original = ws.sync([row(key_path=str(first))])
            ws.private_keys = [core.key_identity(new)]
            result = ws.sync([*original, row('new', host='192.0.2.88', key_path=str(new))])
            bundle = shared_file.read(file)[1]
            self.assertEqual(len(bundle.keys), 1)
            self.assertEqual(bundle.rows[1]['key_path'], '')
            self.assertEqual(result[1]['key_path'], str(new))
            self.assertIn(core.key_identity(new), shared_file.Workspace(store).private_keys)
