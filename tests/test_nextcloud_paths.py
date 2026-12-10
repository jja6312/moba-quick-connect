"""Cross-PC EagerSync mapping, exact-path selection and native-file boundaries."""
import ntpath
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import core
import integration
import nextcloud_paths as cloud
import session_state
import shared_file


class NextcloudPathTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.sync=self.root/'another-drive'/'EagerSync'
        self.key=self.sync/'1keys'/'한글 폴더'/'same.pem';self.key.parent.mkdir(parents=True);self.key.write_bytes(b'SYNTHETIC')
        self.relative=('1keys','한글 폴더','same.pem')
        self.old=r'C:\NextCloud\EagerSync\1keys\한글 폴더\same.pem'
        self.resolver=cloud.Resolver(manual=str(self.sync),folders=[])
        self.guard=patch.object(core,'key_paths',self.resolver);self.guard.start();self.addCleanup(self.guard.stop)

    def test_legacy_absolute_drive_marker_relative_and_explicit_common_paths(self):
        values=[self.old,self.old.replace('C:', 'Q:'),self.old.replace('C:', '_CurrentDrive_:'),
                'EagerSync/1keys/한글 폴더/same.pem','1keys/한글 폴더/same.pem','nextcloud:/EagerSync/1keys/한글 폴더/same.pem']
        for value in values:
            with self.subTest(value=value):
                self.assertEqual(core.key_path_value(value),str(self.key))
                self.assertEqual(core.key_path_issue(value),'')
                self.assertIn('이 PC 경로: '+str(self.key),core.key_path_tooltip(value))

    def test_quoted_and_environment_legacy_paths_resolve_after_expansion(self):
        with patch.dict(os.environ,QC_OLD_ROOT=r'C:\NextCloud\EagerSync'):
            for value in ('"'+self.old+'"',"'"+self.old+"'",r'%QC_OLD_ROOT%\1keys\한글 폴더\same.pem'):
                self.assertEqual(core.key_path_value(value),str(self.key))

    def test_same_filename_elsewhere_is_never_used(self):
        missing=self.old.replace('한글 폴더','other-folder')
        self.assertEqual(core.key_path_value(missing),str(self.sync/'1keys/other-folder/same.pem'))
        self.assertTrue(core.key_path_issue(missing))
        self.assertEqual(self.key.read_bytes(),b'SYNTHETIC')

    def test_non_nextcloud_and_other_providers_keep_original_path(self):
        for value in (r'C:\Unrelated\same.pem',r'C:\Dropbox\EagerSync\1keys\same.pem','',r'D:\NotEagerSync\1keys\same.pem'):
            self.assertEqual(core.key_path_value(value),value)

    def test_unsafe_common_references_never_join_or_search(self):
        for suffix in ('../outside.key','1keys/../../outside.key','/absolute.key','1keys/C:/key','1keys/%2e%2e/key','1keys//key'):
            value='nextcloud:/EagerSync/'+suffix
            self.assertIsNone(self.resolver.reference(value));self.assertEqual(self.resolver.resolve(value),value)

    def test_symlink_escape_is_not_automatically_followed(self):
        outside=self.root/'outside';outside.mkdir();(outside/'secret.pem').write_bytes(b'SYNTHETIC OTHER')
        try:(self.sync/'linked').symlink_to(outside,target_is_directory=True)
        except OSError:self.skipTest('Symlink creation unavailable')
        value='nextcloud:/EagerSync/linked/secret.pem'
        self.assertEqual(self.resolver.resolve(value),value)
        self.assertTrue(core.key_path_issue(value))

    def test_discovery_uses_selected_shared_document_ancestor(self):
        resolver=cloud.Resolver(shared=self.sync/'convinient'/'Connections.zip',folders=[])
        self.assertEqual(resolver.resolve(self.old),str(self.key))
        self.assertEqual(resolver.root_label(),str(self.sync))

    def test_nextcloud_ancestor_finds_eagersync_sibling_for_lazysync_document(self):
        root=self.root/'Nextcloud';eager=root/'EagerSync';eager.mkdir(parents=True)
        resolver=cloud.Resolver(shared=root/'LazySync'/'Connections.zip',folders=[])
        self.assertEqual(resolver.resolve(self.old),str(eager.joinpath(*self.relative)))

    def test_portable_moba_executable_location_can_identify_root(self):
        resolver=cloud.Resolver(executable=self.sync/'convinient/MobaXterm/MobaXterm.exe',folders=[])
        self.assertEqual(resolver.resolve(self.old),str(self.key))

    def test_absent_old_pc_locations_do_not_override_this_pc_client_mapping(self):
        old_root=self.root/'not-on-this-pc'/'NextCloud'/'EagerSync'
        folders=[cloud.SyncFolder(self.sync,('EagerSync',),'current-account')]
        for hints in ({'executable':old_root/'MobaXterm.exe'}, {'shared':old_root/'Connections.zip'}):
            with self.subTest(hints=hints):
                resolver=cloud.Resolver(folders=folders,**hints)
                self.assertEqual(resolver.resolve(self.old),str(self.key))
                self.assertEqual(resolver.root_label(),str(self.sync))

    def test_missing_root_has_actionable_message_and_does_not_guess_drive(self):
        resolver=cloud.Resolver(folders=[])
        path,issue=resolver.lookup(self.old)
        self.assertEqual(path,self.old);self.assertIn('폴더를 선택',issue)

    def test_root_target_and_remote_subtree_mappings(self):
        for folder in (cloud.SyncFolder(self.sync.parent,()),cloud.SyncFolder(self.sync,('EagerSync',)),
                       cloud.SyncFolder(self.sync/'1keys',('EagerSync','1keys'))):
            resolver=cloud.Resolver(folders=[folder]);self.assertEqual(resolver.resolve(self.old),str(self.key))

    def test_two_available_accounts_require_choice_and_selected_document_scopes_account(self):
        other=self.root/'other-sync';other_key=other.joinpath(*self.relative);other_key.parent.mkdir(parents=True);other_key.touch()
        folders=[cloud.SyncFolder(self.sync,('EagerSync',),'a'),cloud.SyncFolder(other,('EagerSync',),'b')]
        resolver=cloud.Resolver(folders=folders)
        self.assertIn('여러',resolver.lookup(self.old)[1]);self.assertEqual(resolver.resolve(self.old),self.old)
        scoped=cloud.Resolver(shared=self.sync/'Connections.zip',folders=folders)
        self.assertEqual(scoped.resolve(self.old),str(self.key))

    def test_more_specific_remote_subtree_has_priority(self):
        wrong=self.root/'stale-root';wrong_key=wrong/'EagerSync';wrong_key=wrong_key.joinpath(*self.relative);wrong_key.parent.mkdir(parents=True);wrong_key.touch()
        folders=[cloud.SyncFolder(wrong,()),cloud.SyncFolder(self.sync/'1keys',('EagerSync','1keys'))]
        self.assertEqual(cloud.Resolver(folders=folders).resolve(self.old),str(self.key))

    def test_accounts_are_not_selected_only_because_one_file_is_available(self):
        folders=[cloud.SyncFolder(self.sync,('EagerSync',),'account-a'),
                 cloud.SyncFolder(self.root/'unavailable-keys',('EagerSync','1keys'),'account-b')]
        self.assertIn('여러',cloud.Resolver(folders=folders).lookup(self.old)[1])

    def test_manual_root_has_priority_and_missing_manual_key_does_not_fall_back(self):
        missing=self.root/'chosen-empty';missing.mkdir()
        resolver=cloud.Resolver(manual=str(missing),folders=[cloud.SyncFolder(self.sync,('EagerSync',))])
        self.assertEqual(resolver.resolve(self.old),str(missing.joinpath(*self.relative)))

    def test_original_existing_explicit_path_wins_over_automatic_detection(self):
        resolver=cloud.Resolver(folders=[cloud.SyncFolder(self.sync,('EagerSync',))])
        self.assertEqual(resolver.resolve(str(self.key)),str(self.key))

    def test_renamed_sync_root_and_former_root_references(self):
        renamed=self.root/'my-company-sync';renamed.mkdir()
        resolver=cloud.Resolver(manual=str(renamed),former_roots=[str(self.sync)],folders=[])
        self.assertEqual(resolver.resolve(str(self.key)),str(renamed.joinpath(*self.relative)))
        self.assertEqual(resolver.reference(str(self.key)),self.relative)

    def test_sync_config_only_reads_mapping_and_preserves_original_bytes(self):
        cfg=self.root/'nextcloud.cfg'
        cfg.write_text('[Accounts]\n0\\Folders\\1\\localPath='+str(self.sync)+'\n0\\Folders\\1\\targetPath=/EagerSync\n'
                       '0\\FoldersWithPlaceholders\\1\\localPath='+str(self.root/'lazy')+'\n0\\FoldersWithPlaceholders\\1\\targetPath=/LazySync\n'
                       '1\\Multifolders\\9\\localPath='+str(self.root/'account-b')+'\n1\\Multifolders\\9\\targetPath=/\n'
                       '0\\authToken=PRIVATE_SYNTHETIC_NOT_USED\n',encoding='utf-8')
        before=cfg.read_bytes();folders=cloud.read_sync_folders([cfg])
        self.assertEqual(len(folders),3);self.assertEqual(folders[0].remote,('EagerSync',))
        self.assertNotIn('PRIVATE_SYNTHETIC',repr(folders));self.assertEqual(cfg.read_bytes(),before)
        self.assertEqual(cloud.Resolver(folders=folders,shared=self.sync/'Connections.zip').resolve(self.old),str(self.key))

    def test_malformed_or_oversize_config_is_skipped(self):
        cfg=self.root/'nextcloud.cfg'
        for text in ('broken', 'x'*(1024*1024+1)):
            cfg.write_text(text);self.assertEqual(cloud.read_sync_folders([cfg]),[])

    def test_key_checks_never_open_key_contents(self):
        real_open=Path.open
        def guarded(path,*args,**kwargs):
            if path==self.key:raise AssertionError('Opened key contents')
            return real_open(path,*args,**kwargs)
        with patch.object(Path,'open',guarded):
            self.assertEqual(core.key_path_issue(self.old),'')
            self.assertIn(str(self.key),core.key_path_tooltip(self.old))

    def test_both_ssh_and_bastion_are_localized_before_native_registration(self):
        source={**core.new_row(core.DEFAULTS),'host':'192.0.2.5','key_path':self.old,
                'bastion_host':'192.0.2.9','bastion_key_path':self.old}
        row=core.normalize(source,check_keys=True)
        self.assertEqual((row['key_path'],row['bastion_key_path']),(str(self.key),str(self.key)))
        record=core.session_line(row).split('=',1)[1].encode('utf-8')
        self.assertTrue(integration.same_connection(record,row))
        self.assertNotIn(b'C:\\NextCloud',record)
        self.assertEqual(source['key_path'],self.old)

    def test_actual_native_old_path_is_still_a_change_not_false_semantic_match(self):
        source={**core.new_row(core.DEFAULTS),'host':'192.0.2.5','key_path':self.old}
        row=core.normalize(source)
        record=core.session_line(row).split('=',1)[1].encode('utf-8').replace(str(self.key).encode('utf-8'),self.old.encode('utf-8'))
        self.assertFalse(integration.same_connection(record,row))

    def test_key_identity_is_portable_but_document_and_target_identity_stays_physical(self):
        self.assertEqual(core.key_identity(self.old),core.key_identity(self.key))
        document=self.sync/'Connections.zip';document.touch()
        store=core.Store(self.root/'pc');session_state.save_disabled(store,document,{('quick connect','server')})
        self.assertIn(core.path_identity(document),store.state['moba_disabled'])
        self.assertNotEqual(core.path_identity(document),core.key_identity(document))

    def test_old_private_key_exclusion_migrates_without_republishing_keys(self):
        store=core.Store(self.root/'pc');ws=shared_file.Workspace(store);doc=self.root/'Connections.zip';ws.create(doc)
        ws.private_keys=[ntpath.normcase(ntpath.normpath(self.old))];ws.remember([])
        restored=shared_file.Workspace(store)
        self.assertEqual(restored.private_keys,[core.key_identity(self.old)])
        restored.include_keys=True
        rows=[{**core.new_row(core.DEFAULTS),'host':'192.0.2.5','key_path':self.old}]
        with patch.object(shared_file.portable,'_read_key',side_effect=AssertionError('Previously excluded key read')):
            packed,keys,_=restored.wire(rows)
        self.assertEqual(keys,{});self.assertEqual(packed[0]['key_path'],'')

    def test_missing_key_approval_has_same_identity_after_rebasing(self):
        missing=self.old.replace('same.pem','missing.pem')
        row=core.normalize({**core.new_row(core.DEFAULTS),'host':'192.0.2.5','key_path':missing},
                           check_keys=True,allow_missing_keys={core.key_identity(missing)})
        self.assertEqual(row['key_path'],str(self.key.with_name('missing.pem')))
