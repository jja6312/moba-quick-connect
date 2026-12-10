import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QMessageBox, QPushButton

import app as ui
import core
import themes
from key_picker import KeyPicker


class PlainKeyPathTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        ui.configure_application(cls.app)

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.key=self.root/'valid key.pem';self.key.write_bytes(b'SYNTHETIC KEY')
        self.store=core.Store(self.root/'pc');self.store.state['moba_exe']=r'C:\Programs\MobaXterm.exe'
        self.window=ui.MainWindow(self.store,dry_run=True,no_tray=True)
        self.window.show();self.app.processEvents()

    def tearDown(self):
        self.window.quitting=True;self.window.close();self.window.deleteLater()
        self.app.processEvents();self.tmp.cleanup()

    def edit_key(self, physical=0):
        grid=self.window.grid
        self.window.activateWindow();grid.setFocus();QTest.qWait(20)
        if physical%2 and grid.isRowHidden(physical):grid.toggle_bastion(physical//2)
        grid.setCurrentCell(physical,5);grid.scrollToItem(grid.item(physical,5));grid.editItem(grid.item(physical,5))
        self.app.processEvents()
        return next(p for p in grid.viewport().findChildren(KeyPicker) if p.isVisible() and not p.closed)

    def test_favorite_controls_and_alias_resolution_are_absent(self):
        self.assertFalse(hasattr(self.window,'key_library'))
        self.assertNotIn('즐겨찾는 키',[b.text() for b in self.window.findChildren(QPushButton)])
        picker=self.window.settings_form.fields['key_path']
        self.assertEqual(picker.findChildren(QComboBox),[])
        picker.setText('Legacy alias')
        self.assertEqual(picker.text(),'Legacy alias')
        self.assertTrue(picker.path_edit.property('keyPathInvalid'))

    def test_browse_uses_literal_path_without_any_favorite_prompt(self):
        picker=self.window.settings_form.fields['key_path']
        with patch.object(ui.QFileDialog,'getOpenFileName',return_value=(str(self.key),'')) as browse, patch.object(QMessageBox,'question',side_effect=AssertionError('Favorite prompt')):
            picker.browse()
        self.assertEqual(browse.call_args.args[3],'모든 파일 (*)')
        self.assertEqual(picker.path_edit.text(),str(self.key))
        self.assertFalse(picker.path_edit.property('keyPathInvalid'))
        self.assertNotIn('favorite_keys',self.store.state)

    def test_valid_missing_and_directory_paths_update_red_state_without_value_changes(self):
        grid=self.window.grid;rows=grid.rows()
        rows[0].update(host='192.0.2.1',key_path=str(self.key))
        rows[1].update(host='192.0.2.2',key_path=str(self.root/'missing.pem'))
        rows[2].update(host='192.0.2.3',key_path=str(self.root))
        grid.set_rows(rows)
        self.assertFalse(grid.item(0,5).data(ui.KEY_ISSUE_ROLE))
        for physical in (2,4):
            self.assertTrue(grid.item(physical,5).data(ui.KEY_ISSUE_ROLE))
            self.assertEqual(grid.item(physical,5).foreground().color(),themes.color(grid,'#ff6b6b'))
        self.assertEqual(grid.rows(),rows)

    def test_external_file_creation_and_deletion_clear_and_restore_error_without_undo_noise(self):
        grid=self.window.grid;path=self.root/'created-later.key'
        grid.item(0,5).setText(str(path));history=len(grid.history)
        self.assertTrue(grid.item(0,5).data(ui.KEY_ISSUE_ROLE))
        path.touch();self.window.refresh_key_status()
        self.assertFalse(grid.item(0,5).data(ui.KEY_ISSUE_ROLE))
        path.unlink();self.window.refresh_key_status()
        self.assertTrue(grid.item(0,5).data(ui.KEY_ISSUE_ROLE))
        self.assertEqual(len(grid.history),history)

    def test_hidden_bastion_error_is_named_in_key_cell_and_clears_after_correction(self):
        grid=self.window.grid;rows=grid.rows()
        rows[0].update(host='192.0.2.1',key_path=str(self.key),bastion_host='192.0.2.9',bastion_key_path=str(self.root/'missing-jump.key'))
        grid.set_rows(rows)
        self.assertTrue(grid.isRowHidden(1))
        self.assertFalse(grid.item(0,5).data(ui.KEY_ISSUE_ROLE))
        self.assertTrue(grid.item(0,5).data(ui.GATEWAY_KEY_ISSUE_ROLE))
        self.assertIn('Bastion 키',grid.item(0,5).toolTip())
        grid.item(1,5).setText(str(self.key))
        self.assertFalse(grid.item(0,5).data(ui.GATEWAY_KEY_ISSUE_ROLE))
        self.assertFalse(grid.item(1,5).data(ui.KEY_ISSUE_ROLE))

    def test_typing_real_path_in_form_clears_red_style_and_keeps_full_text(self):
        self.window.select_page(1);self.app.processEvents()
        picker=self.window.settings_form.fields['key_path']
        picker.setText(str(self.root/'missing.key'));self.assertTrue(picker.path_edit.property('keyPathInvalid'))
        picker.path_edit.selectAll();QTest.keyClicks(picker.path_edit,str(self.key));QTest.qWait(220)
        self.assertEqual(picker.text(),str(self.key))
        self.assertFalse(picker.path_edit.property('keyPathInvalid'))

    def test_enter_commits_literal_paths_and_advances_same_layer_without_search_step(self):
        for physical,field in ((0,'key_path'),(1,'bastion_key_path')):
            picker=self.edit_key(physical);picker.path_edit.setText(str(self.key))
            QTest.keyClick(picker.path_edit,Qt.Key.Key_Return);self.app.processEvents()
            self.assertEqual(self.window.grid.rows()[0][field],str(self.key))
            self.assertEqual((self.window.grid.currentRow(),self.window.grid.currentColumn()),(physical+2,5))

    def test_registration_commits_current_path_editor_before_validation(self):
        self.window.grid.item(0,1).setText('192.0.2.10')
        picker=self.edit_key();picker.path_edit.setText(str(self.key))
        self.window.register_bulk()
        self.assertEqual(self.store.state['connections'][0]['key_path'],str(self.key))

    def test_browse_button_keeps_composite_editor_alive_until_selection_finishes(self):
        picker=self.edit_key()
        with patch.object(ui.QFileDialog,'getOpenFileName',return_value=(str(self.key),'')):
            QTest.mouseClick(picker.browse_button,Qt.MouseButton.LeftButton)
        self.window.grid.commit_editor()
        self.assertEqual(self.window.grid.rows()[0]['key_path'],str(self.key))

    def test_red_color_tracks_dark_light_themes_and_bad_path_stays_editable(self):
        picker=self.window.settings_form.fields['key_path'];missing=str(self.root/'missing.key')
        picker.setText(missing);self.window.grid.item(0,5).setText(missing)
        for theme in ('light','blue','purple'):
            self.window.theme_picker.setCurrentIndex(self.window.theme_picker.findData(theme));self.app.processEvents()
            color=themes.color(self.window,'#ff6b6b').name()
            self.assertIn(color,picker.path_edit.styleSheet())
            self.assertEqual(self.window.grid.item(0,5).foreground().color().name(),color)
            self.assertFalse(picker.path_edit.isReadOnly())

    def test_validation_does_not_open_key_contents(self):
        real_open=Path.open
        def guarded(path,*args,**kwargs):
            if path==self.key:raise AssertionError('Validation read the key contents')
            return real_open(path,*args,**kwargs)
        with patch.object(Path,'open',guarded):
            self.window.settings_form.fields['key_path'].setText(str(self.key))
            self.window.grid.item(0,5).setText(str(self.key));self.window.refresh_key_status()
        self.assertFalse(self.window.grid.item(0,5).data(ui.KEY_ISSUE_ROLE))

    def test_long_literal_path_keeps_window_compact_and_tooltip_preserves_it(self):
        path='C:\\'+'nested\\'*35+'missing.key';self.window.grid.item(0,5).setText(path)
        picker=self.window.settings_form.fields['key_path'];picker.setText(path)
        self.assertLessEqual(self.window.width(),860)
        self.assertIn(path,self.window.grid.item(0,5).toolTip())
