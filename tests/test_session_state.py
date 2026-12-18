from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import core
import integration as moba
import session_state as state


def row(**values):
    return core.normalize({**core.new_row(core.DEFAULTS), 'host': '192.0.2.10', 'name': 'server', **values})


class SessionStateTests(unittest.TestCase):
    def test_staged_choices_keep_applied_baseline_across_restart_and_undo(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = core.Store(tmp); key = state.identity(row())
            state.stage_disabled(store, 'first.zip', {key})
            store = core.Store(tmp)
            self.assertEqual(state.disabled(store, 'first.zip'), {key})
            self.assertEqual(state.applied_disabled(store, 'first.zip'), set())
            state.stage_disabled(store, 'first.zip', set())
            self.assertEqual(state.applied_disabled(store, 'first.zip'), set())
            state.stage_disabled(store, 'first.zip', {key})
            state.mark_applied(store, 'first.zip')
            state.stage_disabled(store, 'first.zip', set())
            state.mark_applied(store, 'first.zip', skipped={key})
            self.assertEqual(state.applied_disabled(core.Store(tmp), 'first.zip'), {key})
            state.mark_applied(store, 'first.zip')
            self.assertFalse(state.applied_disabled(core.Store(tmp), 'first.zip'))
            self.assertFalse(state.disabled(store, 'second.zip'))

    def test_legacy_disabled_migrates_and_rename_keeps_pending_reactivation(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = core.Store(tmp); old, new = state.identity(row()), state.identity(row(name='renamed'))
            state.save_disabled(store, 'first.zip', {old})
            state.stage_disabled(store, 'first.zip', {new}, renames={old:new})
            state.stage_disabled(store, 'first.zip', set())
            self.assertEqual(state.applied_disabled(core.Store(tmp), 'first.zip'), {new})

    def test_staged_save_failure_rolls_back_both_choice_maps(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = core.Store(tmp)
            with patch.object(store, 'save', side_effect=OSError('disk')):
                with self.assertRaises(OSError):
                    state.stage_disabled(store, 'first.zip', {state.identity(row())})
            self.assertNotIn('moba_disabled', store.state)
            self.assertNotIn('moba_applied_disabled', store.state)

    def test_pause_only_selected_imported_record_and_keep_unrelated(self):
        a, b = row(), row(name='other', host='192.0.2.11')
        wanted, managed, excluded = state.plan([], [a], set(), enable=False)
        before = core.export_bytes([a, b]) + b'[Keep]\nData=opaque\xff\n'
        after, _ = moba.reconcile_bookmarks(before, wanted, managed)
        self.assertNotIn(b'server=#', after)
        self.assertIn(b'other=#', after)
        self.assertIn(b'Data=opaque\xff', after)
        self.assertEqual(excluded, {state.identity(a)})

    def test_pause_uses_refreshed_selection_instead_of_stale_apply_history(self):
        old, current = row(), row(user='updated-in-Moba')
        wanted, managed, _ = state.plan([old], [current], set(), enable=False)
        raw = core.export_bytes([current])
        result, _ = moba.reconcile_bookmarks(raw, wanted, managed)
        self.assertNotIn(b'server=#', result)

    def test_resume_selected_keeps_other_paused_and_does_not_add_unregistered(self):
        a, b = row(), row(name='other')
        wanted, managed, excluded = state.plan([], [a], {state.identity(a), state.identity(b)}, enable=True)
        self.assertEqual(wanted, [a])
        self.assertEqual(managed, [])
        self.assertEqual(excluded, {state.identity(b)})

    def test_choices_survive_restart_and_are_private_to_document_and_device(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = core.Store(tmp)
            state.save_disabled(store, 'first.zip', {state.identity(row())})
            self.assertEqual(state.disabled(core.Store(tmp), 'first.zip'), {state.identity(row())})
            self.assertFalse(state.disabled(store, 'second.zip'))
            with patch.object(store, 'save', side_effect=OSError('disk')):
                with self.assertRaises(OSError):
                    state.save_disabled(store, 'first.zip', set())
            self.assertEqual(state.disabled(store, 'first.zip'), {state.identity(row())})

    def test_native_record_options_survive_pause_resume_and_new_edits_win(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ini = root/'Moba.ini'
            a, b = row(), row(name='keep')
            raw = core.export_bytes([a, b]).replace(b'MobaFont%10', b'MobaFont%15')
            ini.write_bytes(raw)
            target = moba.Target('MobaXterm.exe', str(ini), str(ini))
            running = {'yes': True}
            def pids(_): return [123] if running['yes'] else []
            def close(_): running['yes'] = False
            def restart(_): running['yes'] = True
            with patch.object(moba, 'matching_pids', side_effect=pids), patch.object(moba, 'request_normal_close', side_effect=close), patch.object(moba, 'restart', side_effect=restart):
                moba.register(target, [], root/'app', managed=[a], pause=[a])
                self.assertNotIn(b'server=#', ini.read_bytes())
                self.assertIn(b'keep=#', ini.read_bytes())
                snapshot = root/'app/paused-records'/state.snapshot_name(target, a)
                self.assertIn(b'MobaFont%15', snapshot.read_bytes())
                moba.register(target, [a], root/'app', managed=[], resume=[a])
                self.assertEqual(moba.bookmark_records(ini.read_bytes()), moba.bookmark_records(raw))
                moba.register(target, [], root/'app', managed=[a], pause=[a])
                edited = row(user='changed')
                moba.register(target, [edited], root/'app', managed=[], resume=[edited])
                record = moba.bookmark_records(ini.read_bytes())[state.identity(a)]
                self.assertTrue(moba.same_connection(record, edited))
                self.assertIn(b'MobaFont%10', record)

    def test_explicit_pause_snapshots_current_native_record_despite_stale_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            ini = Path(tmp)/'Moba.ini'
            ini.write_bytes(core.export_bytes([row(user='external')]))
            before = ini.read_bytes()
            target = moba.Target('MobaXterm.exe', str(ini), str(ini))
            running = []
            with patch.object(moba, 'matching_pids', side_effect=lambda _: running), patch.object(moba, 'restart', side_effect=lambda _: running.append(1)):
                moba.register(target, [], Path(tmp)/'app', managed=[row()], pause=[row()])
            self.assertNotIn(b'server=#', ini.read_bytes())
            archive = Path(tmp)/'app/paused-records'/state.snapshot_name(target, row())
            self.assertEqual(archive.read_bytes(), moba.bookmark_records(before)[state.identity(row())])

    def test_open_uses_verified_native_tree_and_requires_visible_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            ini = Path(tmp)/'Moba.ini'
            a = row(name='server / literal & name', folder=r'Clients\Project')
            ini.write_bytes(core.export_bytes([a]))
            target = moba.Target('MobaXterm.exe', str(ini), str(ini))
            with patch.object(moba, 'matching_pids', return_value=[1]), patch.object(moba, 'wait_for_window', return_value=None), patch.object(moba.subprocess, 'Popen') as popen, patch.object(moba.moba_ui, 'open_bookmark') as opened:
                moba.open_session(target, a)
                popen.assert_not_called()
                self.assertEqual(opened.call_args.args, (None, a))
                self.assertTrue(opened.call_args.kwargs['verify']())
            with patch.object(moba, 'matching_pids', return_value=[]), patch.object(moba.subprocess, 'Popen') as popen:
                with self.assertRaises(ValueError):
                    moba.open_session(target, a)
                popen.assert_not_called()

    def test_new_instance_without_window_gets_one_close_after_window_appears(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ini = root/'Moba.ini'
            ini.write_bytes(b'[Misc]\nKeep=1\n')
            target = moba.Target('MobaXterm.exe', str(ini), str(ini))
            running = {'yes': True, 'requests': 0}
            def pids(_): return [123] if running['yes'] else []
            def close(_):
                running['requests'] += 1
                if running['requests'] == 1:
                    return 0  # No window yet; no WM_CLOSE was posted.
                running['yes'] = False
                return 1
            def restart(_): running['yes'] = True
            with patch.object(moba, 'matching_pids', side_effect=pids), patch.object(moba, 'request_normal_close', side_effect=close), patch.object(moba, 'restart', side_effect=restart):
                receipt = moba.register(target, [row()], root/'app')
            self.assertEqual(running['requests'], 2)
            self.assertTrue(receipt['active_view_verified'])
            self.assertIn(b'Keep=1', ini.read_bytes())

    def test_ambiguous_bookmark_across_native_views_is_never_opened(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ini, shared = root/'Moba.ini', root/'shared.mxtsessions'
            a = row()
            shared.write_bytes(core.export_bytes([row(host='192.0.2.99')]))
            ini.write_bytes(core.export_bytes([a]) + ('[SharedSessions0]\nFilePath=' + str(shared) + '\n').encode())
            target = moba.Target('MobaXterm.exe', str(ini), str(ini))
            with patch.object(moba, 'matching_pids', return_value=[1]), patch.object(moba, 'wait_for_window', return_value=None), patch.object(moba.subprocess, 'Popen') as popen:
                with self.assertRaisesRegex(ValueError, '여러 목록'):
                    moba.open_session(target, a)
                popen.assert_not_called()

    def test_resume_flushes_unsaved_native_changes_and_never_opens_a_stale_endpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);ini=root/'Moba.ini'
            a, changed=row(),row(host='192.0.2.99')
            ini.write_bytes(core.export_bytes([a]))
            target=moba.Target('MobaXterm.exe',str(ini),str(ini))
            running={'yes':True}
            def pids(_):return [123] if running['yes'] else []
            def close(_):
                ini.write_bytes(core.export_bytes([changed]));running['yes']=False
            def restart(_):running['yes']=True
            with patch.object(moba,'matching_pids',side_effect=pids), patch.object(moba,'request_normal_close',side_effect=close) as closer, patch.object(moba,'restart',side_effect=restart):
                with self.assertRaisesRegex(ValueError,'변경'):
                    moba.register(target,[a],root/'app',managed=[a],resume=[a])
                closer.assert_called_once()
            self.assertEqual(ini.read_bytes(),core.export_bytes([changed]))

    def test_existing_native_options_are_not_replaced_by_old_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = row()
            ini = root/'Moba.ini'
            original = core.export_bytes([a]).replace(b'MobaFont%10', b'MobaFont%20')
            ini.write_bytes(original)
            target = moba.Target('MobaXterm.exe', str(ini), str(ini))
            archive = root/'app/paused-records'
            archive.mkdir(parents=True)
            (archive/state.snapshot_name(target, a)).write_bytes(next(iter(moba.bookmark_records(core.export_bytes([a])).values())))
            with patch.object(moba, 'matching_pids', return_value=[123]), patch.object(moba, 'restart') as restart:
                moba.register(target, [a], root/'app', managed=[])
                restart.assert_not_called()
            self.assertEqual(ini.read_bytes(), original)
