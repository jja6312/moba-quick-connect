import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication, QMessageBox

import app as ui
import core
import integration
import session_state
import shared_file
from test_session_state import row


class SessionInterfaceTests(unittest.TestCase):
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
        self.window.grid.set_rows([row(), row(name='other', host='192.0.2.11')])
        self.window.save_shared(manual=True)
        self.window.grid.setCurrentCell(0, 0)

    def tearDown(self):
        self.window.shared_timer.stop()
        self.window.quitting = True
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        self.tmp.cleanup()

    def test_pause_preserves_shared_rows_and_excludes_it_from_later_bulk(self):
        before = self.window.workspace.path.read_bytes()
        self.window.change_sessions(enable=False)
        self.assertTrue(self.window.row_paused(row()))
        self.assertIn('보관', self.window.grid.verticalHeaderItem(0).text())
        self.assertEqual(self.window.workspace.path.read_bytes(), before)
        self.window.register_bulk()
        self.assertEqual(self.window.workspace.applied, [row(name='other', host='192.0.2.11')])
        self.assertEqual(len(shared_file.read(self.window.workspace.path)[1].rows), 2)

    def test_resume_retains_row_and_restart_restores_pause(self):
        self.window.change_sessions(enable=False)
        restored = ui.MainWindow(core.Store(self.store.root), dry_run=True, no_tray=True)
        try:
            self.assertTrue(restored.row_paused(row()))
            restored.grid.setCurrentCell(0, 0)
            restored.change_sessions(enable=True)
            self.assertFalse(restored.row_paused(row()))
            self.assertEqual(restored.workspace.applied, [row()])
            self.assertEqual(len(restored.grid.rows()), 2)
        finally:
            restored.shared_timer.stop()
            restored.quitting = True
            restored.close()

    def test_all_paused_bulk_has_clear_feedback_and_does_not_register(self):
        session_state.save_disabled(self.store, self.window.workspace.path,
                                    {session_state.identity(r) for r in self.window.grid.rows()})
        with patch.object(self.window, 'start_registration') as start:
            self.window.register_bulk()
            start.assert_not_called()
        self.assertIn('모든 연결이 비활성', self.window.status.text())

    def test_local_rename_stays_paused(self):
        self.window.change_sessions(enable=False)
        self.window.grid.item(0, 0).setText('renamed')
        self.assertTrue(self.window.row_paused(row(name='renamed')))
        self.assertFalse(self.window.row_paused(row()))

    def test_cancel_does_not_change_choice_or_start_worker(self):
        self.window.dry_run = False
        with patch.object(ui.QMessageBox, 'question', return_value=QMessageBox.StandardButton.No), patch.object(self.window, 'start_registration') as start:
            self.window.change_sessions(enable=False)
            start.assert_not_called()
        self.assertFalse(self.window.row_paused(row()))

    def test_worker_opens_only_after_successful_restore(self):
        target = integration.Target('MobaXterm.exe', 'profile.ini', 'sessions.ini')
        worker = ui.RegistrationWorker(target, [row()], self.store.root, [], {'enable': True, 'selected': [row()]})
        received = []
        worker.finished.connect(received.append)
        with patch.object(integration, 'register', return_value={'target': target.to_dict()}) as register, patch.object(integration, 'open_session') as opened:
            worker.run()
            register.assert_called_once()
            opened.assert_called_once_with(target, row())
        self.assertEqual(received[0]['open_requested'], 1)
        with patch.object(integration, 'register', side_effect=ValueError('changed')), patch.object(integration, 'open_session') as opened:
            worker.run()
            opened.assert_not_called()

    def test_open_failure_is_reported_as_restored_not_network_success(self):
        target = integration.Target('MobaXterm.exe', 'profile.ini', 'sessions.ini')
        worker = ui.RegistrationWorker(target, [row()], self.store.root, [], {'enable': True, 'selected': [row()]})
        received = []
        worker.finished.connect(received.append)
        with patch.object(integration, 'register', return_value={'target': target.to_dict()}), patch.object(integration, 'open_session', side_effect=OSError('open failed')):
            worker.run()
        self.assertEqual(received[0]['open_requested'], 0)
        self.assertIn('open failed', received[0]['open_error'])
