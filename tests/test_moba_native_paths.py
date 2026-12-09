import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import core
import integration
import moba_import


class NativeMobaPathTests(unittest.TestCase):
    def test_native_local_appdata_shared_path_and_relative_path_use_profile_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            ini=root/'Moba.ini'
            ini.write_bytes(b'[SharedSessions0]\nFolderName=Shared\nBackendProto=0\nFilePath=_LocalAppDataDir_\\sessions.mxtsessions\n[SharedSessions1]\nFilePath=relative.mxtsessions\n')
            with patch.dict(os.environ, {'LOCALAPPDATA':str(root/'local')}):
                self.assertEqual(integration.shared_files(ini), [('SharedSessions0',root/'local/sessions.mxtsessions'),('SharedSessions1',root/'relative.mxtsessions')])

    def test_remote_backend_cannot_be_mistaken_for_a_local_filename(self):
        with tempfile.TemporaryDirectory() as tmp:
            ini=Path(tmp)/'Moba.ini'
            ini.write_bytes(b'[SharedSessions0]\nFolderName=Shared\nBackendProto=3\nFilePath=server\n')
            with self.assertRaisesRegex(ValueError, '외부'):
                integration.shared_files(ini)
            with self.assertRaisesRegex(ValueError, '외부'):
                moba_import.read_snapshot(ini)

    def test_import_reads_a_native_local_appdata_shared_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            data=core.normalize({**core.new_row(core.DEFAULTS),'host':'192.0.2.10','name':'shared'})
            (root/'share.mxtsessions').write_bytes(core.export_bytes([data]))
            ini=root/'Moba.ini'
            ini.write_bytes(b'[SharedSessions0]\nFolderName=Shared\nBackendProto=0\nFilePath=_LocalAppDataDir_\\share.mxtsessions\n')
            with patch.dict(os.environ, {'LOCALAPPDATA':str(root)}):
                self.assertEqual(moba_import.read_snapshot(ini).rows,[data])

    def test_native_key_tokens_match_same_full_path_but_never_another_directory(self):
        row=core.normalize({**core.new_row(core.DEFAULTS),'host':'192.0.2.10','name':'sample',
                            'key_path':r'_ProfileDir_\Keys\Connection.PEM',
                            'bastion_host':'198.51.100.1','bastion_user':'jump',
                            'bastion_key_path':r'_LocalAppDataDir_\Keys\Jump.PEM'})
        concrete={**row,'key_path':r'C:\Profiles\User\Keys\connection.pem','bastion_key_path':r'C:\Local\Keys\jump.pem'}
        record=core.session_line(concrete).split('=',1)[1].encode()
        record=record.replace(b'C:\\Profiles\\User',b'_ProfileDir_').replace(b'C:\\Local',b'_LocalAppDataDir_')
        with patch.dict(os.environ, {'USERPROFILE':r'C:\Profiles\User','LOCALAPPDATA':r'C:\Local'}):
            self.assertTrue(integration.same_connection(record,concrete))
            self.assertFalse(integration.same_connection(record,{**concrete,'key_path':r'D:\Other\connection.pem'}))
