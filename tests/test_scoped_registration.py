"""Six-row stale-history/missing-Bastion regression, using synthetic metadata."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import core
import integration as moba
import session_state


def connections():
    rows = [core.normalize({**core.new_row(core.DEFAULTS), 'name': f'node-{i}', 'host': f'192.0.2.{i}'}) for i in range(1,7)]
    rows[4].update(bastion_host='192.0.2.99', bastion_user='jump', bastion_port='22',
                   bastion_key_path=r'C:\Example\missing-draft.pem')
    return rows


class ScopedRegistrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        self.rows = connections()
        self.current = [dict(row) for row in self.rows]
        self.current[4].update(user='native-edit', bastion_key_path=r'C:\Example\missing-native.pem')
        self.ini = self.root/'Moba.ini'; self.ini.write_bytes(core.export_bytes(self.current))
        self.target = moba.Target('MobaXterm.exe',str(self.ini),str(self.ini))
        self.running = []

    def tearDown(self):
        self.tmp.cleanup()

    def register(self, rows, **kwargs):
        with patch.object(moba,'matching_pids',side_effect=lambda _:self.running), \
             patch.object(moba,'request_normal_close',side_effect=lambda _:self.running.clear()), \
             patch.object(moba,'restart',side_effect=lambda _:self.running.append(123)):
            return moba.register(self.target,rows,self.root/'pc',**kwargs)

    def test_pause_then_resume_first_row_ignores_fifth_row_conflict_and_missing_key(self):
        original = moba.bookmark_records(self.ini.read_bytes())
        desired, managed, _ = session_state.plan(self.rows,[self.rows[0]],set(),enable=False)
        self.register(desired,managed=managed,pause=[self.rows[0]])
        after = moba.bookmark_records(self.ini.read_bytes())
        self.assertEqual(after,{k:v for k,v in original.items() if k!=session_state.identity(self.rows[0])})
        self.register(self.rows,managed=desired,resume=[self.rows[0]])
        self.assertEqual(moba.bookmark_records(self.ini.read_bytes()),original)

    def test_deactivate_all_never_requires_key_files_or_current_connection_metadata(self):
        before = self.ini.read_bytes()
        self.register([],managed=self.rows,pause=self.rows)
        self.assertEqual(moba.bookmark_records(self.ini.read_bytes()),{})
        for row in self.rows:
            snapshot=self.root/'pc/paused-records'/session_state.snapshot_name(self.target,row)
            self.assertEqual(snapshot.read_bytes(),moba.bookmark_records(before)[session_state.identity(row)])

    def test_changed_selected_record_is_archived_by_identity_and_duplicate_pause_removes_all(self):
        selected = self.rows[4]
        self.register([],managed=self.rows,pause=[selected])
        self.assertNotIn(session_state.identity(selected),moba.bookmark_records(self.ini.read_bytes()))
        duplicate = core.export_bytes([self.current[0]]) + b'[Bookmarks_20]\nSubRep=Quick Connect\n' + core.session_line(self.current[0]).encode() + b'\n'
        self.ini.write_bytes(duplicate)
        receipt=self.register([],managed=self.rows,pause=[self.rows[0]])
        self.assertNotIn(session_state.identity(self.rows[0]),moba.bookmark_records(self.ini.read_bytes()))
        self.assertEqual(Path(receipt['backup']).read_bytes(),duplicate)

    def test_bulk_conflict_replace_uses_reviewed_record_and_key_approval(self):
        with self.assertRaises(moba.BookmarkConflict) as caught:
            moba.preview_registration(self.target,self.rows,self.rows)
        conflict=caught.exception
        self.assertEqual(conflict.existing['user'],'native-edit')
        decisions={conflict.key:{'action':'replace','sha256':conflict.record_sha256}}
        approved={core.key_identity(self.rows[4]['bastion_key_path'])}
        self.register(self.rows,managed=self.rows,allow_missing_keys=approved,decisions=decisions)
        record=moba.bookmark_records(self.ini.read_bytes())[conflict.key]
        self.assertTrue(moba.same_connection(record,self.rows[4]))

    def test_keep_conflict_applies_other_edits_and_preserves_native_record(self):
        with self.assertRaises(moba.BookmarkConflict) as caught:
            moba.preview_registration(self.target,self.rows,self.rows)
        conflict=caught.exception; original=moba.bookmark_records(self.ini.read_bytes())[conflict.key]
        changed=[dict(row) for row in self.rows]; changed[0]['user']='draft-edit'
        decisions={conflict.key:{'action':'keep','sha256':conflict.record_sha256}}
        receipt=self.register(changed,managed=self.rows,allow_missing_keys={core.key_identity(self.rows[4]['bastion_key_path'])},decisions=decisions)
        records=moba.bookmark_records(self.ini.read_bytes())
        self.assertEqual(records[conflict.key],original)
        self.assertTrue(moba.same_connection(records[session_state.identity(changed[0])],changed[0]))
        self.assertEqual(receipt['skipped'],[conflict.key])

    def test_reviewed_replacement_does_not_overwrite_a_record_changed_on_native_close(self):
        with self.assertRaises(moba.BookmarkConflict) as caught:
            moba.preview_registration(self.target,self.rows,self.rows)
        conflict=caught.exception
        latest=[dict(row) for row in self.current];latest[4]['user']='new-unsaved-change'
        self.running.append(123)
        def close(_):
            self.ini.write_bytes(core.export_bytes(latest));self.running.clear()
        with patch.object(moba,'matching_pids',side_effect=lambda _:self.running), patch.object(moba,'request_normal_close',side_effect=close), patch.object(moba,'restart',side_effect=lambda _:self.running.append(123)):
            with self.assertRaises(moba.BookmarkConflict):
                moba.register(self.target,self.rows,self.root/'pc',managed=self.rows,
                              allow_missing_keys={core.key_identity(self.rows[4]['bastion_key_path'])},
                              decisions={conflict.key:{'action':'replace','sha256':conflict.record_sha256}})
        self.assertEqual(self.ini.read_bytes(),core.export_bytes(latest))

    def test_new_unmanaged_name_collision_also_requires_explicit_review(self):
        with self.assertRaises(moba.BookmarkConflict) as caught:
            moba.preview_registration(self.target,[self.rows[4]],[])
        self.assertEqual(caught.exception.key,session_state.identity(self.rows[4]))

    def test_bulk_reflection_removes_disabled_rows_without_replaying_their_stale_metadata(self):
        with self.assertRaises(moba.BookmarkConflict) as caught:
            moba.preview_registration(self.target,self.rows[2:],[],disabled=self.rows[:2])
        conflict=caught.exception
        receipt=self.register(self.rows[2:],managed=[],disabled=self.rows[:2],
                              allow_missing_keys={core.key_identity(self.rows[4]['bastion_key_path'])},
                              decisions={conflict.key:{'action':'keep','sha256':conflict.record_sha256}})
        actual=moba.bookmark_records(self.ini.read_bytes())
        self.assertNotIn(session_state.identity(self.rows[0]),actual)
        self.assertNotIn(session_state.identity(self.rows[1]),actual)
        self.assertTrue(moba.same_connection(actual[conflict.key],self.current[4]))
        self.assertTrue(receipt['active_view_verified'])
