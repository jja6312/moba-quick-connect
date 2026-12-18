import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication

import app as ui
import core
import shared_file
import updates
from test_updates import metadata,open_fixture


class UpdateInterfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([]);ui.configure_application(cls.app)

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.store=core.Store(self.root/'pc');self.window=ui.MainWindow(self.store,dry_run=True,no_tray=True)
        self.window.shared_timer.stop();self.window.key_status_timer.stop()
        major, minor, patch_version = updates.version_tuple(core.VERSION)
        self.release=updates.parse_release(metadata(f'{major}.{minor}.{patch_version+1}'))

    def wait(self,predicate):
        deadline=time.monotonic()+5
        while not predicate() and time.monotonic()<deadline:
            self.app.processEvents();time.sleep(.005)
        self.assertTrue(predicate(),'Update worker did not finish')

    def tearDown(self):
        if self.window.update_dialog:
            self.window.update_dialog.reject()
            self.wait(lambda:self.window.update_dialog is None)
        self.window.quitting=True;self.window.close();self.window.deleteLater();self.app.processEvents();self.tmp.cleanup()

    def show(self,release=None):
        with patch.object(updates,'check_latest',return_value=release or self.release) as checked:
            self.window.update_button.click();self.app.processEvents()
            dialog=self.window.update_dialog
            self.window.show_updates();self.assertIs(dialog,self.window.update_dialog)
            self.wait(lambda:not dialog.busy);checked.assert_called_once()
        return dialog

    def test_current_or_older_version_never_offers_download_or_install(self):
        dialog=self.show(updates.parse_release(metadata(core.VERSION)))
        self.assertIn('최신',dialog.summary.text());self.assertTrue(dialog.action.isHidden())
        self.assertIsNone(dialog.bundle)

    def test_explicit_check_download_folder_and_install_preserve_shared_draft(self):
        self.window.bind_shared(self.root/'Connections.zip',create=True)
        row={**core.new_row(self.store.profile),'name':'unsaved-edit','host':'192.0.2.15'}
        self.window.grid.set_rows([row]);before=self.window.workspace.path.read_bytes()
        dialog=self.show();self.assertIn(self.release.version,dialog.summary.text())
        self.assertEqual(dialog.notes.toPlainText(),self.release.notes)
        with patch('update_dialog.QStandardPaths.writableLocation',return_value=str(self.root/'downloads')),patch.object(updates,'open_url',side_effect=open_fixture):
            dialog.action.click();self.wait(lambda:not dialog.busy)
        dialog.bundle.verify();self.assertIn('다운로드 완료',dialog.summary.text())
        with patch('update_dialog.QDesktopServices.openUrl',return_value=True) as opened:
            dialog.folder.click();self.assertEqual(Path(opened.call_args.args[0].toLocalFile()),dialog.bundle.directory)
        with patch.object(updates,'launch_install') as launch,patch.object(QApplication,'quit') as quit_app:
            dialog.action.click();launch.assert_called_once();quit_app.assert_called_once()
        self.assertIsNone(self.window.update_dialog)
        restored=shared_file.Workspace(core.Store(self.store.root))
        self.assertEqual(restored.draft[0]['name'],'unsaved-edit');self.assertEqual(restored.path.read_bytes(),before)

    def test_unbound_input_is_restored_once_after_update(self):
        row={**core.new_row(self.store.profile),'name':'before-first-share','host':'192.0.2.16'}
        self.window.grid.set_rows([row])
        with patch.object(updates,'launch_install'),patch.object(QApplication,'quit'):
            self.window.install_update(object())
        restored=ui.MainWindow(core.Store(self.store.root),dry_run=True,no_tray=True)
        try:
            self.assertEqual(restored.grid.rows()[0]['name'],'before-first-share')
            self.assertNotIn('update_resume_rows',core.Store(self.store.root).state)
        finally:
            restored.shared_timer.stop();restored.key_status_timer.stop();restored.quitting=True;restored.close()

    def test_failed_draft_preservation_never_launches_or_quits(self):
        self.window.bind_shared(self.root/'Connections.zip',create=True)
        with patch.object(self.window.workspace,'remember',side_effect=OSError('fixture save failure')), \
             patch.object(updates,'launch_install') as launch,patch.object(QApplication,'quit') as quit_app:
            with self.assertRaisesRegex(ValueError,'보관하지'):self.window.install_update(object())
            launch.assert_not_called();quit_app.assert_not_called()
        self.assertFalse(self.window.quitting)

    def test_network_failure_can_retry_and_does_not_create_downloads(self):
        with patch.object(updates,'check_latest',side_effect=TimeoutError):
            self.window.show_updates();self.app.processEvents();dialog=self.window.update_dialog
            self.wait(lambda:not dialog.busy)
        self.assertTrue(dialog.action.isHidden());self.assertFalse(dialog.retry.isHidden())
        with patch.object(updates,'check_latest',return_value=self.release):
            dialog.retry.click();self.wait(lambda:not dialog.busy)
        self.assertFalse(dialog.action.isHidden());self.assertIsNone(dialog.bundle)

    def test_cancel_and_quit_during_check_wait_for_worker_without_destroying_it(self):
        gate=threading.Event()
        def pending():gate.wait(3);return self.release
        try:
            with patch.object(updates,'check_latest',side_effect=pending),patch.object(QApplication,'quit') as quit_app:
                self.window.show_updates();self.app.processEvents();dialog=self.window.update_dialog
                self.wait(lambda:dialog.busy)
                self.window.quit_app();quit_app.assert_not_called();self.assertTrue(dialog.busy)
                gate.set();self.wait(lambda:self.window.update_dialog is None)
        finally:gate.set()

    def test_registration_in_progress_blocks_update_handoff(self):
        self.window.registration_thread=object()
        try:
            with patch.object(updates,'launch_install') as launch,self.assertRaisesRegex(ValueError,'반영이 끝난'):
                self.window.install_update(object())
            launch.assert_not_called()
        finally:self.window.registration_thread=None
