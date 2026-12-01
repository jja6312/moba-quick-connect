import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QMessageBox

import app as ui
import core
import shared_file as shared


class SharedInterfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        ui.configure_application(cls.app)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = core.Store(self.root / 'pc')
        self.window = ui.MainWindow(self.store, dry_run=True, no_tray=True)
        self.path = self.root / 'Connections.mobaquick.zip'
        self.window.bind_shared(self.path, create=True)

    def tearDown(self):
        self.window.shared_timer.stop()
        self.window.quitting = True
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        self.tmp.cleanup()

    def row(self, **values):
        return core.normalize({**core.new_row(core.DEFAULTS), 'host': '192.0.2.10', 'name': 'server', **values})

    def test_bound_file_poll_saves_and_remote_changes_refresh_grid(self):
        self.window.grid.set_rows([self.row()])
        self.window.poll_shared()
        self.assertEqual(shared.read(self.path)[1].rows, [self.row()])
        self.path.write_bytes(shared.pack([self.row(user='phone')], {}, {}))
        self.window.poll_shared()
        self.assertEqual(self.window.grid.rows()[0]['user'], 'phone')
        self.assertEqual(self.window.bulk_action.text(), 'MobaXterm 반영')
        self.assertEqual(self.store.state['connections'], [])

    def test_auto_conflict_pauses_and_missing_file_does_not_clear_table(self):
        self.window.grid.set_rows([self.row()])
        self.window.poll_shared()
        self.window.grid.item(0, 1).setText('192.0.2.11')
        self.path.write_bytes(shared.pack([self.row(host='192.0.2.12')], {}, {}))
        self.window.poll_shared()
        self.assertTrue(self.window.shared_error)
        self.assertEqual(self.window.shared_save.text(), '비교 후 저장')
        self.assertEqual(self.window.grid.rows()[0]['host'], '192.0.2.11')
        self.path.unlink()
        self.assertFalse(self.window.save_shared(manual=True))
        self.assertEqual(self.window.grid.rows()[0]['host'], '192.0.2.11')

    def test_all_delete_requires_manual_confirmation(self):
        self.window.grid.set_rows([self.row()])
        self.window.poll_shared()
        self.window.grid.set_rows([core.new_row(core.DEFAULTS)])
        self.window.poll_shared()
        self.assertEqual(len(shared.read(self.path)[1].rows), 1)
        with patch.object(ui.QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
            self.assertTrue(self.window.save_shared(manual=True))
        self.assertEqual(shared.read(self.path)[1].rows, [])

    def test_key_sharing_toggle_cancel_keeps_keys_private(self):
        with patch.object(ui.QMessageBox, 'question', return_value=QMessageBox.StandardButton.No):
            self.window.shared_keys.click()
        self.assertFalse(self.window.workspace.include_keys)
        self.assertFalse(self.window.shared_keys.isChecked())

    def test_fixing_incomplete_input_resumes_automatic_save(self):
        self.window.grid.set_rows([{**core.new_row(core.DEFAULTS), 'name': 'in progress'}])
        self.window.poll_shared()
        self.assertTrue(self.window.shared_error)
        self.window.grid.item(0, 1).setText('192.0.2.99')
        self.window.poll_shared()
        self.assertFalse(self.window.shared_error)
        self.assertEqual(shared.read(self.path)[1].rows[0]['host'], '192.0.2.99')

    def test_restart_restores_unsaved_conflicting_draft(self):
        self.window.grid.set_rows([self.row()])
        self.window.poll_shared()
        self.window.grid.item(0, 0).setText('unfinished rename')
        self.window.retain_shared_draft()
        restored = ui.MainWindow(core.Store(self.store.root), dry_run=True, no_tray=True)
        try:
            self.assertEqual(restored.grid.rows()[0]['name'], 'unfinished rename')
            self.assertEqual(restored.workspace.path, self.path)
        finally:
            restored.shared_timer.stop()
            restored.quitting = True
            restored.close()

    def test_active_cell_is_never_committed_or_replaced_by_poll(self):
        self.window.show()
        self.window.grid.set_rows([self.row()])
        self.window.poll_shared()
        self.window.grid.setCurrentCell(0, 1)
        self.window.grid.editItem(self.window.grid.item(0, 1))
        self.app.processEvents()
        self.path.write_bytes(shared.pack([self.row(host='192.0.2.12')], {}, {}))
        with patch.object(self.window.grid, 'commit_editor', side_effect=AssertionError('timer committed edit')):
            self.window.poll_shared()
        self.assertEqual(shared.read(self.path)[1].rows[0]['host'], '192.0.2.12')
