import hashlib
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

import app as ui
import core
import moba_import
import shared_file


def row(name='server', **values):
    return core.normalize({**core.new_row(core.DEFAULTS), 'name': name, 'host': '192.0.2.10', **values})


class MobaImportInterfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        ui.configure_application(cls.app)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = core.Store(self.root/'pc')
        self.window = ui.MainWindow(self.store, dry_run=True, no_tray=True)
        self.window.bind_shared(self.root/'Connections.mobaquick.zip', create=True)
        self.window.grid.set_rows([row('existing')])
        self.window.save_shared()
        self.source = self.root/'MobaXterm.ini'
        self.source.write_bytes(core.export_bytes([row('from Moba')]))
        self.snapshot = moba_import.read_snapshot(self.source)

    def tearDown(self):
        self.window.shared_timer.stop()
        self.window.quitting = True
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        self.tmp.cleanup()

    def digest(self):
        return hashlib.sha256(self.window.workspace.path.read_bytes()).hexdigest()

    def test_preview_shows_both_modes_and_does_not_change_input_on_cancel(self):
        dialog = ui.MobaImportDialog(self.window, self.source)
        self.assertEqual(dialog.preview.rowCount(), 1)
        self.assertTrue(dialog.confirm.isEnabled())
        self.assertEqual([dialog.mode.itemData(i) for i in range(2)], ['missing', 'replace'])
        dialog.reject()
        self.assertEqual(self.window.grid.rows()[0]['name'], 'existing')
        dialog.deleteLater()

    def test_overwrite_saves_shared_document_keeps_backup_and_source_unchanged(self):
        raw = self.source.read_bytes()
        with patch.object(ui.QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
            self.assertTrue(self.window.apply_moba_import(self.snapshot, 'replace', self.digest()))
        self.assertEqual(shared_file.read(self.window.workspace.path)[1].rows[0]['name'], 'from Moba')
        self.assertIn('existing', (self.store.root/'moba-import-previous.json').read_text())
        self.assertEqual(self.source.read_bytes(), raw)

    def test_missing_only_uses_review_choice_for_same_ip_and_keyless_filename(self):
        with patch.object(self.window, 'choose_moba_conflict', return_value=('both', None)) as choose, \
             patch.object(ui.QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
            self.assertTrue(self.window.apply_moba_import(self.snapshot, 'missing', self.digest()))
        choose.assert_called_once()
        self.assertEqual(len(shared_file.read(self.window.workspace.path)[1].rows), 2)

    def test_conflict_cancel_and_final_confirmation_cancel_are_atomic(self):
        before = self.window.grid.rows()
        original = self.window.workspace.path.read_bytes()
        with patch.object(self.window, 'choose_moba_conflict', return_value=('cancel', None)):
            self.assertFalse(self.window.apply_moba_import(self.snapshot, 'missing', self.digest()))
        with patch.object(ui.QMessageBox, 'question', return_value=QMessageBox.StandardButton.No):
            self.assertFalse(self.window.apply_moba_import(self.snapshot, 'replace', self.digest()))
        self.assertEqual(self.window.grid.rows(), before)
        self.assertEqual(self.window.workspace.path.read_bytes(), original)
        self.assertFalse((self.store.root/'moba-import-previous.json').exists())

    def test_source_or_shared_file_change_during_review_blocks_import(self):
        before = self.window.grid.rows()
        original_digest = self.digest()
        self.window.workspace.path.write_bytes(shared_file.pack([row('phone update')], {}, {}))
        with patch.object(ui.QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
            with self.assertRaisesRegex(ValueError, '공유 파일이 변경'):
                self.window.apply_moba_import(self.snapshot, 'replace', original_digest)
        self.assertEqual(self.window.grid.rows(), before)
        self.source.write_bytes(core.export_bytes([row('changed Moba')]))
        with self.assertRaisesRegex(ValueError, 'Moba 세션 파일이 변경'):
            self.window.apply_moba_import(self.snapshot, 'replace', self.digest())

    def test_dialog_comparison_contains_every_field_and_explicit_choices(self):
        dialog = ui.MobaConflictDialog(row(user='new'), [(0, row('old'))], self.window)
        table = dialog.findChild(ui.QTableWidget)
        self.assertEqual(table.rowCount(), 11)
        self.assertEqual(table.item(3, 2).text(), 'new')
        self.assertEqual(dialog.decision, ('cancel', None))
        dialog.reject()
        dialog.deleteLater()

    def test_import_does_not_call_registration_or_close_moba(self):
        with patch.object(ui.QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes), \
             patch.object(ui.integration, 'register', side_effect=AssertionError('must not register')), \
             patch.object(ui.integration, 'request_normal_close', side_effect=AssertionError('must not close')):
            self.assertTrue(self.window.apply_moba_import(self.snapshot, 'replace', self.digest()))

    def test_key_sharing_declined_keeps_new_key_private_and_existing_shared_key(self):
        key = self.root/'original.pem';key.write_bytes(b'SYNTHETIC SHARED KEY')
        self.window.workspace.include_keys = True
        self.window.grid.set_rows([row('existing', key_path=str(key))])
        self.assertTrue(self.window.save_shared())
        missing = self.root/'unread-private-new.pem'
        self.source.write_bytes(core.export_bytes([row('new', host='192.0.2.55', key_path=str(missing))]))
        snapshot = moba_import.read_snapshot(self.source)
        with patch.object(ui.QMessageBox, 'question', side_effect=[QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No]), \
             patch.object(ui.QMessageBox, 'exec', return_value=QMessageBox.StandardButton.Ok):
            self.assertTrue(self.window.apply_moba_import(snapshot, 'missing', self.digest()))
        bundle = shared_file.read(self.window.workspace.path)[1]
        self.assertEqual(len(bundle.keys), 1)
        self.assertEqual(bundle.rows[1]['key_path'], '')
        self.assertEqual(self.window.grid.rows()[1]['key_path'], str(missing))
