"""Duplicate native bookmark reviews with real files and synthetic metadata."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import core
import integration as moba
import session_state


def row(**values):
    return core.normalize({**core.new_row(core.DEFAULTS), 'name': 'gateway',
                           'host': '192.0.2.10', **values})


def duplicate_ini(*rows, same_section=False):
    if same_section:
        return (b'[Bookmarks]\r\nSubRep=Quick Connect\r\nImgNum=41\r\n' +
                b''.join(core.session_line(r).encode() + b'\r\n' for r in rows))
    return b''.join(core.export_bytes([r]).replace(b'[Bookmarks]', f'[Bookmarks_{i}]'.encode())
                    for i, r in enumerate(rows))


class DuplicateRegistrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        self.wanted = row(user='shared', key_path=r'C:\NextCloud\EagerSync\EagerSync\1keys\shared.pem')
        self.a = row(user='native-a', key_path=r'_CurrentDrive_:\NextCloud\EagerSync\EagerSync\1keys\native.pem')
        self.b = row(user='native-b')
        self.other = row(name='other', host='192.0.2.20')
        self.original = duplicate_ini(self.a, self.b, self.other) + b'[Keep]\nOpaque=\xff\x80\n'
        self.ini = self.root/'Moba.ini'; self.ini.write_bytes(self.original)
        self.target = moba.Target('MobaXterm.exe', str(self.ini), str(self.ini))
        self.running = [123]

    def tearDown(self):
        self.tmp.cleanup()

    def review(self, rows=None, managed=None, **kwargs):
        with self.assertRaises(moba.BookmarkConflict) as caught:
            moba.preview_registration(self.target, rows or [self.wanted, self.other], managed or [], **kwargs)
        return caught.exception

    def register(self, rows, **kwargs):
        with patch.object(moba, 'matching_pids', side_effect=lambda _: self.running), \
             patch.object(moba, 'request_normal_close', side_effect=lambda _: self.running.clear()), \
             patch.object(moba, 'restart', side_effect=lambda _: self.running.append(123)):
            return moba.register(self.target, rows, self.root/'pc',
                                 allow_missing_keys={core.key_identity(r['key_path']) for r in [self.wanted, self.a, *rows]}, **kwargs)

    def test_preview_reviews_all_records_once_without_writing(self):
        conflict = self.review()
        self.assertEqual(conflict.record_count, 2)
        self.assertEqual([r['user'] for r in conflict.existing_records], ['native-a', 'native-b'])
        self.assertEqual(conflict.sections, ['Bookmarks_0', 'Bookmarks_1'])
        self.assertEqual(self.ini.read_bytes(), self.original)

    def test_replace_consolidates_reviewed_duplicates_and_applies_other_rows(self):
        conflict = self.review()
        changed = {**self.other, 'user': 'changed'}
        # The other edit is an unchanged record owned by this document.
        receipt = self.register([self.wanted, changed], managed=[self.other],
            decisions={conflict.key: {'action': 'replace', 'sha256': conflict.record_sha256}})
        records = moba.bookmark_records(self.ini.read_bytes())
        self.assertEqual(len(records), 2)
        self.assertTrue(moba.same_connection(records[conflict.key], self.wanted))
        self.assertTrue(moba.same_connection(records[session_state.identity(changed)], changed))
        self.assertIn(b'Opaque=\xff\x80', self.ini.read_bytes())
        self.assertEqual(Path(receipt['backup']).read_bytes(), self.original)
        self.assertTrue(receipt['active_view_verified'])

    def test_skip_keeps_every_duplicate_byte_and_finishes_other_edits(self):
        conflict = self.review()
        changed = {**self.other, 'user': 'changed'}
        receipt = self.register([self.wanted, changed], managed=[self.other],
            decisions={conflict.key: {'action': 'keep', 'sha256': conflict.record_sha256}})
        raw = self.ini.read_bytes()
        for old, new in zip(moba.bookmark_groups(self.original)[conflict.key], moba.bookmark_groups(raw)[conflict.key]):
            self.assertEqual(raw[new.start:new.end], self.original[old.start:old.end])
        records = moba.bookmark_records(raw, only={session_state.identity(changed)})
        self.assertTrue(moba.same_connection(records[session_state.identity(changed)], changed))
        self.assertEqual(receipt['skipped'], [conflict.key])
        self.assertTrue(receipt['active_view_verified'])

    def test_identical_duplicates_still_require_review_then_consolidate(self):
        self.ini.write_bytes(duplicate_ini(self.wanted, self.wanted, same_section=True))
        conflict = self.review([self.wanted])
        self.register([self.wanted], decisions={conflict.key: {'action': 'replace', 'sha256': conflict.record_sha256}})
        self.assertEqual(len(moba.bookmark_records(self.ini.read_bytes())), 1)

    def test_second_record_change_addition_or_removal_invalidates_review(self):
        conflict = self.review()
        decision = {conflict.key: {'action': 'replace', 'sha256': conflict.record_sha256}}
        for rows in ((self.a, row(user='later'), self.other), (self.a, self.b, self.a, self.other), (self.a, self.other)):
            with self.subTest(rows=len(rows)):
                current = duplicate_ini(*rows); self.ini.write_bytes(current)
                with self.assertRaises(moba.BookmarkConflict), patch.object(moba, 'request_normal_close') as close:
                    moba.register(self.target, [self.wanted], self.root/'pc', decisions=decision,
                                  allow_missing_keys={core.key_identity(self.wanted['key_path'])})
                close.assert_not_called(); self.assertEqual(self.ini.read_bytes(), current)

    def test_duplicate_change_during_close_is_preserved_and_restarted(self):
        conflict = self.review()
        current = duplicate_ini(self.a, row(user='unsaved'), self.other)
        def close(_):
            self.ini.write_bytes(current); self.running.clear()
        with patch.object(moba, 'matching_pids', side_effect=lambda _: self.running), \
             patch.object(moba, 'request_normal_close', side_effect=close), \
             patch.object(moba, 'restart', side_effect=lambda _: self.running.append(123)) as restart:
            with self.assertRaises(moba.BookmarkConflict):
                moba.register(self.target, [self.wanted], self.root/'pc',
                    allow_missing_keys={core.key_identity(self.wanted['key_path'])},
                    decisions={conflict.key: {'action': 'replace', 'sha256': conflict.record_sha256}})
            restart.assert_called_once()
        self.assertEqual(self.ini.read_bytes(), current)

    def test_unrelated_duplicates_do_not_block_scoped_registration_or_resume(self):
        added = row(name='new', host='192.0.2.30')
        self.register([added], resume=[added])
        generated = (core.session_line(added) + '\r\n').encode()
        self.assertEqual(self.ini.read_bytes().replace(generated, b''), self.original)
        self.assertTrue(moba.active_view_contains(self.target, [added]))
        with patch.object(moba, 'matching_pids', return_value=[123]), \
             patch.object(moba, 'wait_for_window', return_value=None), \
             patch.object(moba.moba_ui, 'open_bookmark', return_value=True) as opened:
            moba.open_session(self.target, added)
            opened.assert_called_once()

    def test_pause_all_duplicates_then_resume_restores_one_reviewed_connection(self):
        self.register([], pause=[self.a])
        self.assertNotIn(b'gateway=#', self.ini.read_bytes())
        self.assertIn(b'other=#', self.ini.read_bytes())
        backups = list((self.root/'pc/backups').glob('*.bak'))
        self.assertEqual(backups[0].read_bytes(), self.original)
        self.register([self.a], resume=[self.a])
        records = moba.bookmark_records(self.ini.read_bytes())
        self.assertTrue(moba.same_connection(records[session_state.identity(self.a)], self.a))

    def test_unselected_same_name_in_other_folder_and_commented_records_are_untouched(self):
        unrelated = row(folder='Elsewhere', user='different')
        extra = duplicate_ini(unrelated) + b';gateway=#105#comment\n'
        self.ini.write_bytes(self.original + extra)
        conflict = self.review()
        self.assertEqual(conflict.record_count, 2)
        self.register([self.wanted], decisions={conflict.key: {'action': 'replace', 'sha256': conflict.record_sha256}})
        self.assertTrue(self.ini.read_bytes().endswith(extra))

    def test_two_duplicate_groups_are_reviewed_independently(self):
        second = row(name='second', host='192.0.2.40')
        self.ini.write_bytes(self.original + duplicate_ini(second, second).replace(b'Bookmarks_', b'Bookmarks_2'))
        first = self.review([self.wanted, second]); choices = {first.key: {'action': 'keep', 'sha256': first.record_sha256}}
        with self.assertRaises(moba.BookmarkConflict) as caught:
            moba.preview_registration(self.target, [self.wanted, second], [], decisions=choices)
        self.assertEqual(caught.exception.key, session_state.identity(second))
        choices[caught.exception.key] = {'action': 'replace', 'sha256': caught.exception.record_sha256}
        receipt = self.register([self.wanted, second], decisions=choices)
        self.assertTrue(receipt['active_view_verified'])

    def test_same_folder_later_section_is_not_added_again(self):
        before=duplicate_ini(self.other,self.wanted)
        self.ini.write_bytes(before)
        self.assertEqual(moba.preview_registration(self.target,[self.wanted],[]),(before,0))

    def test_deleted_managed_duplicate_can_be_reviewed_and_removed(self):
        with self.assertRaises(moba.BookmarkConflict) as caught:
            moba.preview_registration(self.target,[],[self.a])
        conflict=caught.exception;self.assertIsNone(conflict.wanted)
        receipt=self.register([],managed=[self.a],decisions={conflict.key:{'action':'replace','sha256':conflict.record_sha256}})
        self.assertNotIn(b'gateway=#',self.ini.read_bytes());self.assertTrue(receipt['active_view_verified'])

    def test_skipped_group_removed_by_moba_is_not_recreated_from_shared_draft(self):
        conflict=self.review();self.ini.write_bytes(core.export_bytes([self.other]))
        changed={**self.other,'user':'shared-edit'}
        receipt=self.register([self.wanted,changed],managed=[self.other],
                             decisions={conflict.key:{'action':'keep','sha256':conflict.record_sha256}})
        records=moba.bookmark_records(self.ini.read_bytes())
        self.assertNotIn(conflict.key,records)
        self.assertTrue(moba.same_connection(records[session_state.identity(changed)],changed))
        self.assertEqual(receipt['skipped'],[conflict.key])
