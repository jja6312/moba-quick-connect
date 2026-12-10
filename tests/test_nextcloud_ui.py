"""Actual Qt path display/editor/settings without touching user sync folders."""
import copy
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication, QMessageBox
from PySide6.QtCore import QSettings
from PySide6.QtTest import QTest
import app as ui
import core
import nextcloud_paths
from key_picker import KeyPicker


class NextcloudUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([]);ui.configure_application(cls.app)

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.sync=self.root/'PC-B'/'EagerSync';self.key=self.sync/'1keys'/'example.pem'
        self.key.parent.mkdir(parents=True);self.key.write_bytes(b'SYNTHETIC')
        self.old=r'Z:\NextCloud\EagerSync\1keys\example.pem'
        self.store=core.Store(self.root/'pc');self.store.state['eagersync_root']=str(self.sync)
        self.store.state['moba_exe']=r'C:\Programs\MobaXterm.exe'
        self.window=ui.MainWindow(self.store,dry_run=True,no_tray=True);self.window.show();self.app.processEvents()
        self.grid=self.window.grid;self.grid.item(0,1).setText('192.0.2.10');self.grid.item(0,5).setText(self.old)

    def tearDown(self):
        self.window.quitting=True;self.window.close();self.window.deleteLater();self.app.processEvents();self.tmp.cleanup()
        core.configure_key_paths({})

    def test_old_path_displays_current_local_path_and_tooltip_explains_common_location(self):
        item=self.grid.item(0,5)
        self.assertEqual(item.text(),self.old)
        self.assertEqual(item.data(ui.KEY_LOCAL_PATH_ROLE),str(self.key))
        self.assertFalse(item.data(ui.KEY_ISSUE_ROLE))
        self.assertIn('Nextcloud 공통 위치: EagerSync/1keys/example.pem',item.toolTip())
        self.assertIn(str(self.key),item.toolTip())
        self.assertEqual(item.data(ui.Qt.ItemDataRole.AccessibleTextRole),str(self.key))

    def test_copy_uses_actual_current_pc_path_and_editor_starts_with_it(self):
        self.window.activateWindow();self.grid.setFocus();QTest.qWait(20)
        self.grid.setCurrentCell(0,5);self.grid.copy()
        self.assertEqual(QApplication.clipboard().text(),str(self.key))
        self.grid.editItem(self.grid.item(0,5));self.app.processEvents()
        picker=next(p for p in self.grid.viewport().findChildren(KeyPicker) if p.isVisible() and not p.closed)
        self.assertEqual(picker.text(),str(self.key));self.grid.commit_editor()
        self.assertEqual(self.grid.rows()[0]['key_path'],str(self.key))

    def test_root_picker_cancel_preserves_all_values(self):
        before=copy.deepcopy(self.store.state);rows=self.grid.rows()
        with patch.object(ui.QFileDialog,'getExistingDirectory',return_value=''):
            self.window.pick_eagersync()
        self.assertEqual(self.store.state,before);self.assertEqual(self.grid.rows(),rows)
        self.assertTrue(self.window.eagersync_field.isReadOnly())

    def test_switching_root_keeps_draft_and_marks_missing_keys_until_file_appears(self):
        self.window.select_page(1);form=self.window.settings_form
        form.fields['user'].setText('draft-user');form.fields['key_path'].setText(self.old)
        form.jump.setChecked(True);form.jump_expand.setChecked(True)
        other=self.root/'renamed-sync';other.mkdir()
        self.window.set_eagersync_root(str(other))
        expected=other/'1keys'/'example.pem'
        self.assertEqual(form.fields['user'].text(),'draft-user');self.assertTrue(form.jump_expand.isChecked())
        self.assertTrue(self.grid.item(0,5).data(ui.KEY_ISSUE_ROLE))
        self.assertEqual(self.grid.item(0,5).data(ui.KEY_LOCAL_PATH_ROLE),str(expected))
        self.assertEqual(self.window.eagersync_field.text(),str(other))
        expected.parent.mkdir();expected.touch();self.window.refresh_key_status()
        self.assertFalse(self.grid.item(0,5).data(ui.KEY_ISSUE_ROLE))
        self.assertEqual(core.Store(self.store.root).state['eagersync_root'],str(other))
        self.assertIn(str(self.sync),self.store.state['eagersync_former_roots'])

    def test_failed_root_save_keeps_settings_and_resolver(self):
        before=copy.deepcopy(self.store.state);resolver=core.key_paths
        other=self.root/'another';other.mkdir()
        with patch.object(self.store,'save',side_effect=OSError('fixture failure')):
            self.window.set_eagersync_root(str(other))
        self.assertEqual(self.store.state,before);self.assertIs(core.key_paths,resolver)
        self.assertEqual(self.grid.item(0,5).data(ui.KEY_LOCAL_PATH_ROLE),str(self.key))

    def test_registration_uses_current_path_for_target_and_collapsed_bastion(self):
        self.grid.item(1,1).setText('192.0.2.99');self.grid.item(1,5).setText(self.old)
        self.window.register_bulk()
        row=self.store.state['connections'][0]
        self.assertEqual(row['key_path'],str(self.key));self.assertEqual(row['bastion_key_path'],str(self.key))
        self.assertTrue(self.grid.isRowHidden(1))

    def test_root_settings_are_local_only_and_do_not_touch_shared_file(self):
        document=self.root/'Connections.zip'
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes):
            self.window.bind_shared(document,create=True)
        before=document.read_bytes();other=self.root/'other';other.mkdir()
        self.window.set_eagersync_root(str(other))
        self.assertEqual(document.read_bytes(),before)
        self.assertNotIn('eagersync_root',document.read_bytes().decode('latin1'))

    def test_actual_qsettings_format_with_unicode_folder_is_discovered(self):
        cfg=self.root/'nextcloud.cfg';folder=self.root/'동기화 폴더';folder.mkdir()
        settings=QSettings(str(cfg),QSettings.Format.IniFormat)
        settings.setValue(r'Accounts/0/FoldersWithPlaceholders/1/localPath',str(folder))
        settings.setValue(r'Accounts/0/FoldersWithPlaceholders/1/targetPath','/EagerSync')
        settings.sync()
        mappings=nextcloud_paths.read_sync_folders([cfg])
        self.assertEqual(len(mappings),1);self.assertEqual(mappings[0].local,folder)
        self.assertEqual(mappings[0].remote,('EagerSync',))

    def test_nested_root_recovery_stays_fixed_in_editor_save_and_refresh(self):
        nested=self.root/'Nextcloud'/'EagerSync'/'EagerSync'
        key=nested/'1keys'/'example.pem';key.parent.mkdir(parents=True);key.write_bytes(b'SYNTHETIC')
        self.window.set_eagersync_root(str(nested))
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes):
            self.window.bind_shared(self.root/'Connections.zip',create=True)
        bad=str(nested.joinpath(*(['EagerSync']*6),'1keys','example.pem'))
        row={**core.new_row(self.store.profile),'host':'192.0.2.10','key_path':bad,
             'bastion_host':'192.0.2.99','bastion_key_path':bad}
        self.grid.set_rows([row])
        self.assertIn('복구',self.grid.item(0,5).toolTip())
        for _ in range(12):
            self.window.refresh_key_status();self.assertTrue(self.window.save_shared())
            current=self.grid.rows()[0]
            self.assertEqual((current['key_path'],current['bastion_key_path']),(str(key),str(key)))
            self.assertFalse(self.grid.item(0,5).data(ui.KEY_ISSUE_ROLE))
        self.window.activateWindow();self.grid.setFocus();QTest.qWait(20)
        self.grid.setCurrentCell(0,5);self.grid.editItem(self.grid.item(0,5));self.app.processEvents()
        picker=next(p for p in self.grid.viewport().findChildren(KeyPicker) if p.isVisible() and not p.closed)
        self.assertEqual(picker.text(),str(key));self.grid.commit_editor()
        self.assertTrue(list(self.store.root.glob('key-path-recovery-*.json')))
        self.assertEqual(self.window.workspace.draft[0]['key_path'],str(key))

    def test_ambiguous_recovery_remains_red_and_does_not_publish(self):
        for relative in ('1keys/example.pem','EagerSync/1keys/example.pem'):
            key=self.sync/relative;key.parent.mkdir(parents=True,exist_ok=True);key.touch()
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes):
            self.window.bind_shared(self.root/'Connections.zip',create=True)
        bad=str(self.sync/'EagerSync'/'EagerSync'/'1keys'/'example.pem')
        self.grid.set_rows([{**core.new_row(self.store.profile),'host':'192.0.2.10','key_path':bad}])
        self.assertIn('여러',self.grid.item(0,5).data(ui.KEY_ISSUE_ROLE))
        # A keyless document may save connection metadata despite a private
        # missing path. With key inclusion requested, no candidate may be read.
        self.window.workspace.include_keys=True
        before=self.window.workspace.path.read_bytes()
        self.assertFalse(self.window.save_shared());self.assertEqual(self.window.workspace.path.read_bytes(),before)
