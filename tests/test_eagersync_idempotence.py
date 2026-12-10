"""Regression for repeating a mapped Windows path through real application boundaries."""
import ntpath
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import core
import integration
import nextcloud_paths as cloud
import shared_file


class EagerSyncIdempotenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name)
        self.root=self.base/'Nextcloud'/'EagerSync'/'EagerSync'
        self.key=self.root/'1keys'/'team'/'example.pem';self.key.parent.mkdir(parents=True);self.key.write_bytes(b'SYNTHETIC KEY')
        self.resolver=cloud.Resolver(manual=str(self.root),folders=[])
        guard=patch.object(core,'key_paths',self.resolver);guard.start();self.addCleanup(guard.stop)
        self.bad=str(self.root.joinpath(*(['EagerSync']*6),'1keys','team','example.pem'))

    def test_windows_manual_root_is_removed_before_generic_legacy_anchor(self):
        root=r'C:\NextCloud\EagerSync\EagerSync'
        resolver=cloud.Resolver(manual=root,folders=[])
        self.assertEqual(resolver.reference(root+r'\1keys\team\example.pem'),('1keys','team','example.pem'))

    def test_windows_sync_mapping_is_removed_before_generic_legacy_anchor(self):
        root=r'C:\NextCloud\EagerSync\EagerSync'
        resolver=cloud.Resolver(folders=[cloud.SyncFolder(Path(root),('EagerSync',))])
        self.assertEqual(resolver.reference(root+r'\1keys\team\example.pem'),('1keys','team','example.pem'))

    def test_sync_root_directory_is_reported_as_missing_key_without_identity_crash(self):
        resolver=cloud.Resolver(folders=[cloud.SyncFolder(self.root.parent,())])
        with patch.object(core,'key_paths',resolver):
            self.assertTrue(core.key_path_issue(str(self.root)))
            self.assertEqual(core.key_identity(self.root),core.path_identity(self.root))
            with self.assertRaises(ValueError):
                core.normalize({**core.new_row(core.DEFAULTS),'host':'192.0.2.10','key_path':str(self.root)},check_keys=True)

    def test_longest_former_root_is_used(self):
        resolver=cloud.Resolver(manual=r'D:\Current',former_roots=[r'C:\NextCloud\EagerSync',r'C:\NextCloud\EagerSync\EagerSync'],folders=[])
        self.assertEqual(resolver.reference(r'C:\NextCloud\EagerSync\EagerSync\1keys\team\example.pem'),('1keys','team','example.pem'))

    def test_windows_resolution_is_fixed_after_first_conversion_for_100_passes(self):
        root=r'C:\NextCloud\EagerSync\EagerSync'
        resolver=cloud.Resolver(manual=root,folders=[])
        value=r'Z:\NextCloud\EagerSync\1keys\team\example.pem'
        expected=ntpath.join(root,'1keys','team','example.pem')
        # Lexical Windows coverage also runs on Linux; native Qt tests use real Windows files.
        with patch.object(resolver,'contained',side_effect=lambda base,parts:ntpath.join(str(base),*parts)),patch.object(cloud,'is_file',return_value=False):
            for _ in range(100):
                value=resolver.resolve(value);self.assertEqual(value,expected)

    def test_real_file_normalization_is_fixed_for_both_keys(self):
        row={**core.new_row(core.DEFAULTS),'host':'192.0.2.10','key_path':str(self.key),
             'bastion_host':'192.0.2.99','bastion_key_path':str(self.key)}
        for _ in range(100):
            row=core.normalize(row,check_keys=True)
            self.assertEqual((row['key_path'],row['bastion_key_path']),(str(self.key),str(self.key)))

    def test_missing_key_approval_survives_100_nested_root_normalizations(self):
        missing=str(self.key.with_name('missing.pem'))
        row={**core.new_row(core.DEFAULTS),'host':'192.0.2.10','key_path':missing}
        approved={core.key_identity(missing)}
        for _ in range(100):
            row=core.normalize(row,check_keys=True,allow_missing_keys=approved)
            self.assertEqual(row['key_path'],missing)

    def test_native_ini_registration_uses_exact_repaired_paths(self):
        source={**core.new_row(core.DEFAULTS),'host':'192.0.2.10','key_path':self.bad,
                'bastion_host':'192.0.2.99','bastion_key_path':self.bad}
        row=core.normalize(source,check_keys=True)
        ini=self.base/'Moba.ini';ini.write_bytes(b'[Misc]\nKeep=original\n')
        target=integration.Target('MobaXterm.exe',str(ini),str(ini));running=[]
        with patch.object(integration,'matching_pids',side_effect=lambda _:running),patch.object(integration,'restart',side_effect=lambda _:running.append(1)):
            result=integration.register(target,[row],self.base/'pc')
        self.assertTrue(result['active_view_verified'])
        record=next(iter(integration.bookmark_records(ini.read_bytes()).values()))
        self.assertTrue(integration.same_connection(record,row))
        self.assertEqual(row['key_path'],str(self.key));self.assertEqual(row['bastion_key_path'],str(self.key))
        self.assertEqual(source['key_path'],self.bad)

    def test_corrupted_repeated_prefix_recovers_exact_existing_relative_file(self):
        self.assertEqual(self.resolver.resolve(self.bad),str(self.key))
        self.assertEqual(core.key_path_issue(self.bad),'')
        self.assertIn('복구',core.key_path_tooltip(self.bad))
        self.assertIn(self.bad,core.key_path_tooltip(self.bad))

    def test_recovery_remains_fixed_after_file_disappears(self):
        value=self.resolver.resolve(self.bad);self.assertEqual(value,str(self.key))
        self.key.unlink()
        for _ in range(30):
            value=self.resolver.resolve(value);self.assertEqual(value,str(self.key))
        self.assertTrue(core.key_path_issue(value))

    def test_existing_legitimate_nested_eagersync_directory_is_preserved(self):
        nested=self.root/'EagerSync'/'1keys'/'team'/'example.pem';nested.parent.mkdir(parents=True);nested.touch()
        self.assertEqual(self.resolver.resolve(str(nested)),str(nested))
        self.assertNotIn('복구',self.resolver.describe(str(nested)))

    def test_two_existing_recovery_paths_are_ambiguous(self):
        nested=self.root/'EagerSync'/'1keys'/'team'/'example.pem';nested.parent.mkdir(parents=True);nested.touch()
        path,issue=self.resolver.lookup(self.bad)
        self.assertEqual(path,self.bad);self.assertIn('여러',issue)
        self.assertTrue(core.key_path_issue(self.bad))

    def test_missing_recovery_target_is_not_guessed_by_filename(self):
        self.key.unlink();other=self.root/'other'/'example.pem';other.parent.mkdir();other.touch()
        self.assertEqual(self.resolver.resolve(self.bad),self.bad)
        self.assertTrue(core.key_path_issue(self.bad))

    def test_recovery_never_follows_symlink_outside_root(self):
        outside=self.base/'outside';outside.mkdir();(outside/'example.pem').touch()
        try:(self.root/'linked').symlink_to(outside,target_is_directory=True)
        except OSError:self.skipTest('Symlink unavailable')
        value=str(self.root/'EagerSync'/'EagerSync'/'linked'/'example.pem')
        self.assertEqual(self.resolver.resolve(value),value)

    def test_recovery_uses_only_metadata_and_stable_key_identity(self):
        with patch.object(Path,'open',side_effect=AssertionError('Opened file contents')):
            self.assertEqual(core.key_identity(self.bad),core.key_identity(self.key))
            self.assertEqual(core.key_path_issue(self.bad),'')
            self.assertIn('복구',core.key_path_tooltip(self.bad))

    def test_recovered_private_key_exclusion_is_preserved_across_restart(self):
        store=core.Store(self.base/'pc');ws=shared_file.Workspace(store);ws.create(self.base/'Connections.zip')
        original_id='nextcloud:/eagersync/'+('EagerSync/'*6)+'1keys/team/example.pem'
        ws.private_keys=[original_id];ws.remember([])
        restored=shared_file.Workspace(store);restored.include_keys=True
        rows=[{**core.new_row(core.DEFAULTS),'host':'192.0.2.10','key_path':self.bad}]
        with patch.object(shared_file.portable,'_read_key',side_effect=AssertionError('Excluded key read')):
            _,keys,_=restored.wire(rows)
        self.assertEqual(keys,{})
        self.assertIn(original_id,restored.private_keys)
        self.assertIn(core.key_identity(self.key),restored.private_keys)

    def test_shared_save_restore_and_native_record_do_not_grow(self):
        store=core.Store(self.base/'pc');ws=shared_file.Workspace(store);ws.create(self.base/'Connections.zip')
        rows=[{**core.new_row(core.DEFAULTS),'host':'192.0.2.10','key_path':self.bad,
               'bastion_host':'192.0.2.99','bastion_key_path':self.bad}]
        with patch.object(shared_file.portable,'_read_key',side_effect=AssertionError('Keyless save read key')):
            for _ in range(12):
                rows=ws.sync(rows);ws=shared_file.Workspace(store)
                self.assertEqual((rows[0]['key_path'],rows[0]['bastion_key_path']),(str(self.key),str(self.key)))
        backups=list(store.root.glob('key-path-recovery-*.json'))
        self.assertEqual(len(backups),1)
        self.assertEqual(json.loads(backups[0].read_text(encoding='utf-8'))['draft'][0]['key_path'],self.bad)
        record=core.session_line(rows[0]).split('=',1)[1].encode('utf-8')
        self.assertTrue(integration.same_connection(record,rows[0]))
        self.assertEqual(self.key.read_bytes(),b'SYNTHETIC KEY')

    def test_backup_failure_precedes_key_read_and_shared_or_cache_changes(self):
        store=core.Store(self.base/'pc');ws=shared_file.Workspace(store);doc=self.base/'Connections.zip';ws.create(doc)
        ws.include_keys=True;before_doc=doc.read_bytes();before_cache=ws.cache.read_bytes()
        atomic=store._atomic
        def fail(path,raw):
            if path.name.startswith('key-path-recovery-'):raise OSError('recovery backup denied')
            atomic(path,raw)
        rows=[{**core.new_row(core.DEFAULTS),'host':'192.0.2.10','key_path':self.bad}]
        with patch.object(store,'_atomic',side_effect=fail),patch.object(shared_file.portable,'_read_key',side_effect=AssertionError('Read before backup')):
            with self.assertRaises(OSError):ws.sync(rows)
        self.assertEqual(doc.read_bytes(),before_doc);self.assertEqual(ws.cache.read_bytes(),before_cache)

    def test_original_cached_bad_draft_is_backed_up_even_if_editor_already_corrected(self):
        store=core.Store(self.base/'pc');ws=shared_file.Workspace(store);ws.create(self.base/'Connections.zip')
        rows=[{**core.new_row(core.DEFAULTS),'host':'192.0.2.10','key_path':self.bad}]
        # Emulate the cache produced by the previous release, before recovery exists.
        state={'path':str(ws.path),'base':[],'draft':rows,'include_keys':False}
        original=json.dumps(state).encode();ws.cache.write_bytes(original)
        restored=shared_file.Workspace(store)
        restored.remember([{**rows[0],'key_path':str(self.key)}])
        self.assertIn(original,[p.read_bytes() for p in store.root.glob('key-path-recovery-*.json')])

    def test_already_excluded_corrupt_raw_path_remains_excluded_if_long_file_appears(self):
        original_id='nextcloud:/eagersync/'+('EagerSync/'*6)+'1keys/team/example.pem'
        exclusions=core.migrate_key_identities([original_id])
        self.assertIn(original_id,exclusions);self.assertIn(core.key_identity(self.key),exclusions)
        long=Path(self.bad);long.parent.mkdir(parents=True);long.write_bytes(b'ANOTHER SYNTHETIC KEY')
        store=core.Store(self.base/'pc');ws=shared_file.Workspace(store);ws.include_keys=True;ws.private_keys=exclusions
        rows=[{**core.new_row(core.DEFAULTS),'host':'192.0.2.10','key_path':self.bad}]
        with patch.object(shared_file.portable,'_read_key',side_effect=AssertionError('Excluded long key read')):
            self.assertEqual(ws.wire(rows)[1],{})

    def test_oversize_relative_reference_does_not_trigger_recovery_scan(self):
        value='nextcloud:/EagerSync/'+'EagerSync/'*200+'1keys/example.pem'
        with patch.object(cloud,'is_file',side_effect=AssertionError('Scanned overlong path')):
            self.assertIsNone(self.resolver.reference(value));self.assertEqual(self.resolver.resolve(value),value)
