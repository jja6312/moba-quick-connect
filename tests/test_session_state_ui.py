import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

import app as ui
import core
import integration
import session_state
import shared_file
from test_session_state import row
from test_scoped_registration import connections
from test_duplicate_registration import duplicate_ini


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
            self.assertEqual(restored.workspace.applied, [])
            restored.register_bulk()
            self.assertEqual(len(restored.workspace.applied), 2)
            self.assertEqual(len(restored.grid.rows()), 2)
        finally:
            restored.shared_timer.stop()
            restored.quitting = True
            restored.close()

    def test_all_paused_bulk_still_verifies_the_native_list(self):
        session_state.save_disabled(self.store, self.window.workspace.path,
                                    {session_state.identity(r) for r in self.window.grid.rows()})
        with patch.object(self.window, 'start_registration') as start:
            self.window.register_bulk()
            start.assert_called_once()
            self.assertEqual(start.call_args.args[0],[])

    def test_local_rename_stays_paused(self):
        self.window.change_sessions(enable=False)
        self.window.grid.item(0, 0).setText('renamed')
        self.assertTrue(self.window.row_paused(row(name='renamed')))
        self.assertFalse(self.window.row_paused(row()))

    def test_toggle_does_not_confirm_check_keys_or_start_native_work(self):
        self.window.dry_run = False
        with patch.object(QMessageBox, 'question', side_effect=AssertionError('Toggle showed confirmation')), \
             patch.object(self.window, 'review_key_paths', side_effect=AssertionError('Toggle checked keys')), \
             patch.object(self.window, 'start_registration') as start:
            self.window.change_sessions(enable=False)
            self.window.change_sessions(enable=True)
            start.assert_not_called()
        self.assertFalse(self.window.row_paused(row()))
        self.assertEqual(self.window.workspace.applied, [])

    def test_worker_opens_only_after_successful_restore(self):
        target = integration.Target('MobaXterm.exe', 'profile.ini', 'sessions.ini')
        worker = ui.RegistrationWorker(target, [row()], self.store.root, [], [row()])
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
        worker = ui.RegistrationWorker(target, [row()], self.store.root, [], [row()])
        received = []
        worker.finished.connect(received.append)
        with patch.object(integration, 'register', return_value={'target': target.to_dict()}), patch.object(integration, 'open_session', side_effect=OSError('open failed')):
            worker.run()
        self.assertEqual(received[0]['open_requested'], 0)
        self.assertIn('open failed', received[0]['open_error'])

    def test_actual_row_toggle_changes_only_that_row_without_selecting_it(self):
        self.window.show(); self.app.processEvents()
        toggle = self.window.grid.verticalHeader().toggles[1]
        QTest.mouseClick(toggle, Qt.MouseButton.LeftButton)
        self.assertTrue(self.window.row_paused(row(name='other', host='192.0.2.11')))
        self.assertFalse(self.window.row_paused(row()))
        self.assertFalse(toggle.isChecked())
        QTest.mouseClick(toggle, Qt.MouseButton.LeftButton)
        self.assertFalse(self.window.row_paused(row(name='other', host='192.0.2.11')))
        self.assertTrue(toggle.isChecked())

    def test_global_controls_update_every_connection_including_unselected_rows(self):
        self.window.pause_action.click()
        self.assertTrue(all(self.window.row_paused(r) for r in self.window.grid.rows()))
        self.window.resume_action.click()
        self.assertFalse(any(self.window.row_paused(r) for r in self.window.grid.rows()))
        self.assertEqual(self.window.workspace.applied, [])
        with patch.object(self.window, 'start_registration') as start:
            self.window.resume_action.click()
            start.assert_not_called()

    def test_failed_choice_save_restores_visible_state(self):
        self.window.show(); self.app.processEvents()
        toggle = self.window.grid.verticalHeader().toggles[0]
        with patch.object(self.store, 'save', side_effect=OSError('disk full')):
            toggle.click()
        self.assertTrue(toggle.isChecked())
        self.assertFalse(self.window.row_paused(row()))
        self.assertIn('disk full', self.window.status.text())

    def test_removed_rows_hide_their_toggles_before_deferred_widget_cleanup(self):
        self.window.show(); self.app.processEvents()
        old_toggle = self.window.grid.verticalHeader().toggles[1]
        self.window.grid.set_rows([row()])
        self.assertTrue(old_toggle.isHidden())
        self.assertFalse(old_toggle.isEnabled())

    def test_missing_key_ok_continues_registration_and_keeps_local_path(self):
        missing = str(self.root/'missing.pem')
        self.window.grid.set_rows([row(key_path=missing)])
        self.window.workspace.include_keys = True
        with patch.object(QMessageBox, 'exec', return_value=QMessageBox.StandardButton.Ok) as warning, patch.object(self.window, 'start_registration') as start:
            self.window.register_bulk()
        warning.assert_called_once()
        self.assertEqual(start.call_args.kwargs['approved_keys'], {core.key_identity(missing)})
        self.assertEqual(start.call_args.args[0][0]['key_path'], missing)
        self.assertEqual(shared_file.read(self.window.workspace.path)[1].keys, {})

    def test_missing_key_cancel_preserves_shared_file_and_does_not_register(self):
        before = self.window.workspace.path.read_bytes()
        self.window.grid.set_rows([row(key_path=str(self.root/'missing.pem'))])
        with patch.object(QMessageBox, 'exec', return_value=QMessageBox.StandardButton.Cancel), patch.object(self.window, 'start_registration') as start:
            self.window.register_bulk()
            start.assert_not_called()
        self.assertEqual(self.window.workspace.path.read_bytes(), before)

    def test_worker_carries_reviewed_path_through_registration_and_native_open(self):
        missing = str(self.root/'missing.pem'); selected = row(key_path=missing)
        approved = {core.key_identity(missing)}
        target = integration.Target('MobaXterm.exe', 'profile.ini', 'sessions.ini')
        worker = ui.RegistrationWorker(target, [selected], self.store.root, [], [selected], approved)
        with patch.object(integration, 'register', return_value={'target': target.to_dict()}) as register, patch.object(integration, 'open_session') as opened:
            worker.run()
            self.assertEqual(register.call_args.kwargs['allow_missing_keys'], approved)
            self.assertEqual(opened.call_args.kwargs['allow_missing_keys'], approved)

    def wait_registration(self):
        for _ in range(500):
            self.app.processEvents()
            if self.window.registration_thread is None:
                return
            time.sleep(.01)
        self.fail('Registration worker did not finish')

    def test_real_worker_defers_mixed_choices_then_applies_once_and_opens_only_restored(self):
        self.window.shared_timer.stop(); self.window.key_status_timer.stop()
        rows = [row(), row(name='other', host='192.0.2.11'), row(name='third', host='192.0.2.12')]
        ini = self.root/'Moba.ini'
        original = core.export_bytes(rows).replace(b'MobaFont%10', b'MobaFont%15')
        ini.write_bytes(original)
        target = integration.Target('MobaXterm.exe', str(ini), str(ini)); running = [123]
        self.window.grid.set_rows(rows); self.window.workspace.applied = rows
        self.window.workspace.applied_target = target.to_dict(); self.window.dry_run = False
        with patch.object(integration, 'find_target', return_value=target), \
             patch.object(integration, 'matching_pids', side_effect=lambda _:running), \
             patch.object(integration, 'request_normal_close', side_effect=lambda _:running.clear()) as close, \
             patch.object(integration, 'restart', side_effect=lambda _:running.append(123)) as restart, \
             patch.object(integration, 'open_session') as opened, \
             patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
            self.window.change_sessions(enable=False, indices=[0, 1])
            self.window.change_sessions(enable=True, indices=[0])
            self.assertEqual(ini.read_bytes(), original)
            close.assert_not_called(); restart.assert_not_called(); opened.assert_not_called()
            self.window.bulk_action.click(); self.wait_registration()
            close.assert_called_once(); restart.assert_called_once(); opened.assert_not_called()
            self.assertNotIn(session_state.identity(rows[1]), integration.bookmark_records(ini.read_bytes()))
            self.assertEqual(session_state.applied_disabled(self.store, self.window.workspace.path), {session_state.identity(rows[1])})
            before = ini.read_bytes(); close.reset_mock(); restart.reset_mock()
            self.window.change_sessions(enable=True, indices=[1])
            self.window.change_sessions(enable=False, indices=[0])
            # An unrelated edit must also be reflected when restoring a subset.
            self.window.grid.item(4, core.FIELDS.index('user')).setText('edited')
            self.assertEqual(ini.read_bytes(), before)
            close.assert_not_called(); opened.assert_not_called()
            self.window.bulk_action.click(); self.wait_registration()
            close.assert_called_once(); restart.assert_called_once()
            opened.assert_called_once_with(target, rows[1])
            records = integration.bookmark_records(ini.read_bytes())
            self.assertNotIn(session_state.identity(rows[0]), records)
            self.assertIn(b'MobaFont%15', records[session_state.identity(rows[1])])
            self.assertTrue(integration.same_connection(records[session_state.identity(rows[2])], {**rows[2], 'user':'edited'}))
            self.assertIn('세션 1개 열기', self.window.status.text())
            self.window.bulk_action.click(); self.wait_registration()
            opened.assert_called_once()

    def test_cancel_apply_keeps_choices_for_later_and_does_not_close_moba(self):
        self.window.workspace.applied = self.window.grid.rows()
        self.window.dry_run = False
        self.window.change_sessions(enable=False, indices=[0])
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No), \
             patch.object(integration, 'request_normal_close') as close:
            self.window.register_bulk()
            close.assert_not_called()
        self.assertTrue(self.window.row_paused(row()))
        self.assertEqual(session_state.applied_disabled(self.store, self.window.workspace.path), set())
        self.assertIsNone(self.window.registration_thread)

    def test_failed_apply_retains_reactivation_until_successful_retry(self):
        self.window.shared_timer.stop(); self.window.key_status_timer.stop()
        session_state.save_disabled(self.store, self.window.workspace.path, {session_state.identity(row())})
        self.window.change_sessions(enable=True, indices=[0])
        ini = self.root/'Moba.ini'; ini.write_bytes(core.export_bytes([row(name='other', host='192.0.2.11')]))
        target = integration.Target('MobaXterm.exe', str(ini), str(ini))
        self.window.dry_run = False
        with patch.object(integration, 'find_target', return_value=target), \
             patch.object(integration, 'register', side_effect=ValueError('retry required')), \
             patch.object(integration, 'open_session') as opened:
            self.window.register_bulk(); self.wait_registration()
            opened.assert_not_called()
        self.assertIn(session_state.identity(row()), session_state.applied_disabled(self.store, self.window.workspace.path))
        with patch.object(integration, 'find_target', return_value=target), \
             patch.object(integration, 'register', return_value={'target':target.to_dict()}), \
             patch.object(integration, 'open_session') as opened:
            self.window.register_bulk(); self.wait_registration()
            opened.assert_called_once_with(target, row())
        self.assertFalse(session_state.applied_disabled(self.store, self.window.workspace.path))

    def test_conflict_dialog_buttons_return_scoped_review_and_cancel(self):
        wanted=row();record=next(iter(integration.bookmark_records(core.export_bytes([row(user='native')])).values()))
        conflict=integration.BookmarkConflict(wanted,wanted,record)
        for text, action in [('공유 변경 적용','replace'),('이 연결 건너뛰기','keep'),('취소',None)]:
            def click_button(title=text):
                dialog=self.app.activeModalWidget()
                next(button for button in dialog.buttons() if button.text()==title).click()
            QTimer.singleShot(0,click_button)
            result=self.window.review_moba_conflict(conflict)
            self.assertEqual(result,None if action is None else {'action':action,'sha256':conflict.record_sha256})

    def test_bulk_conflict_cancel_does_not_close_or_change_native_records(self):
        ini=self.root/'Moba.ini';ini.write_bytes(core.export_bytes([row(user='native-edit')]))
        before=ini.read_bytes();target=integration.Target('MobaXterm.exe',str(ini),str(ini))
        self.window.workspace.applied=[row()];self.window.workspace.applied_target=target.to_dict()
        self.window.dry_run=False
        with patch.object(integration,'find_target',return_value=target), patch.object(self.window,'review_moba_conflict',return_value=None) as review, patch.object(integration,'request_normal_close') as close:
            self.window.start_registration([row()])
            review.assert_called_once();close.assert_not_called()
        self.assertEqual(ini.read_bytes(),before)
        self.assertIsNone(self.window.registration_thread)

    def test_real_warning_and_duplicate_buttons_finish_worker_and_apply_other_rows(self):
        self.window.shared_timer.stop();self.window.key_status_timer.stop()
        wanted=row(key_path=r'C:\Example\shared-missing.pem')
        first=row(user='native-one',key_path=r'_CurrentDrive_:\Example\native.pem')
        second=row(user='native-two');other=row(name='other',host='192.0.2.11')
        changed={**other,'user':'shared-edit'}
        ini=self.root/'Moba.ini';target=integration.Target('MobaXterm.exe',str(ini),str(ini))
        self.window.dry_run=False
        for action, button in [('replace','공유 변경 적용'),('keep','이 연결 건너뛰기')]:
            with self.subTest(action=action):
                original=duplicate_ini(first,second,other);ini.write_bytes(original);running=[123];seen=[]
                self.window.grid.set_rows([wanted,changed]);self.window.workspace.applied=[other]
                self.window.workspace.applied_target=target.to_dict()
                def click():
                    dialog=self.app.activeModalWidget()
                    if not isinstance(dialog,QMessageBox):return
                    seen.append(dialog.windowTitle())
                    if dialog.windowTitle()=='키 파일 경로 확인':
                        dialog.button(QMessageBox.StandardButton.Ok).click();QTimer.singleShot(0,click)
                    else:
                        self.assertIn('2개',dialog.text())
                        self.assertIn('native-one',dialog.detailedText());self.assertIn('native-two',dialog.detailedText())
                        next(b for b in dialog.buttons() if b.text()==button).click()
                with patch.object(integration,'find_target',return_value=target), \
                     patch.object(integration,'matching_pids',side_effect=lambda _:running), \
                     patch.object(integration,'request_normal_close',side_effect=lambda _:running.clear()), \
                     patch.object(integration,'restart',side_effect=lambda _:running.append(123)) as restart:
                    QTimer.singleShot(0,click)
                    self.window.start_registration([wanted,changed]);self.wait_registration()
                    restart.assert_called_once()
                self.assertEqual(seen,['키 파일 경로 확인','MobaXterm 연결 변경 확인'])
                self.assertIn('반영했습니다',self.window.status.text());self.assertFalse(self.window.status_error)
                self.assertTrue(self.window.centralWidget().isEnabled());self.assertIsNone(self.window.registration_thread)
                groups=integration.bookmark_groups(ini.read_bytes())
                self.assertTrue(integration.same_connection(groups[session_state.identity(other)][0].record,changed))
                if action=='replace':
                    self.assertEqual(len(groups[session_state.identity(wanted)]),1)
                    self.assertTrue(integration.same_connection(groups[session_state.identity(wanted)][0].record,wanted))
                    self.assertEqual(self.window.workspace.applied,[wanted,changed])
                else:
                    self.assertEqual([e.record for e in groups[session_state.identity(wanted)]],
                                     [e.record for e in integration.bookmark_groups(original)[session_state.identity(wanted)]])
                    self.assertEqual(self.window.workspace.applied,[changed]);self.assertIn('충돌 1개',self.window.status.text())

    def test_duplicate_cancel_keeps_all_records_and_does_not_start_worker(self):
        ini=self.root/'Moba.ini';original=duplicate_ini(row(user='one'),row(user='two'))
        ini.write_bytes(original);target=integration.Target('MobaXterm.exe',str(ini),str(ini))
        self.window.dry_run=False
        def cancel():
            dialog=self.app.activeModalWidget()
            next(b for b in dialog.buttons() if b.text()=='취소').click()
        with patch.object(integration,'find_target',return_value=target),patch.object(integration,'request_normal_close') as close:
            QTimer.singleShot(0,cancel);self.window.start_registration([row()])
            close.assert_not_called()
        self.assertEqual(ini.read_bytes(),original);self.assertIsNone(self.window.registration_thread)

    def test_bulk_removes_native_sessions_readded_after_local_state_became_inactive(self):
        self.window.shared_timer.stop()
        rows=self.window.grid.rows();ini=self.root/'Moba.ini';ini.write_bytes(core.export_bytes(rows))
        target=integration.Target('MobaXterm.exe',str(ini),str(ini));running=[123]
        session_state.save_disabled(self.store,self.window.workspace.path,{session_state.identity(r) for r in rows})
        self.window.workspace.applied=[];self.window.dry_run=False
        with patch.object(integration,'find_target',return_value=target), \
             patch.object(integration,'matching_pids',side_effect=lambda _:running), \
             patch.object(integration,'request_normal_close',side_effect=lambda _:running.clear()), \
             patch.object(integration,'restart',side_effect=lambda _:running.append(123)):
            self.window.register_bulk();self.wait_registration()
        self.assertEqual(integration.bookmark_records(ini.read_bytes()),{})
        self.assertIn('비활성 2개',self.window.status.text())

    def test_global_deactivate_waits_for_apply_even_when_already_inactive(self):
        session_state.save_disabled(self.store,self.window.workspace.path,
                                    {session_state.identity(r) for r in self.window.grid.rows()})
        with patch.object(self.window,'start_registration') as start:
            self.window.pause_action.click()
            start.assert_not_called()
            self.window.register_bulk()
            start.assert_called_once()
            self.assertEqual(start.call_args.args[0], [])
