"""Public update metadata, download integrity, cancellation and native handoff."""
import base64
import copy
from dataclasses import replace
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import urllib.request

import updates

INSTALLER = b'@echo off\r\nif not exist "%CLOUDRAGON_SETUP_PAYLOAD_FILE%" exit /b 7\r\necho success>installed.marker\r\nexit /b 0\r\n'
PAYLOAD = b'SYNTHETIC UPDATE PAYLOAD' * 4000


def metadata(version='1.12.1'):
    def asset(name, raw):
        return {'name':name,'size':len(raw),'digest':'sha256:'+hashlib.sha256(raw).hexdigest(),
                'browser_download_url':updates.RELEASE_BASE+'/download/v'+version+'/'+name}
    return {'tag_name':'v'+version,'draft':False,'prerelease':False,'html_url':updates.RELEASE_BASE+'/tag/v'+version,
            'body':'합성 업데이트 변경 내용','assets':[asset('Install.cmd',INSTALLER),asset('moba-quick-connect-v'+version+'-payload.zip',PAYLOAD)]}


class Response(io.BytesIO):
    def __init__(self, raw, url): super().__init__(raw); self.url=url
    def geturl(self): return self.url


def open_fixture(url):
    return Response(INSTALLER if url.endswith('Install.cmd') else PAYLOAD, url)


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.release=updates.parse_release(metadata())
    def tearDown(self): self.tmp.cleanup()
    def download(self):
        with patch.object(updates,'open_url',side_effect=open_fixture):return updates.download(self.release,self.root)

    def test_versions_use_numeric_components_and_never_offer_same_or_older(self):
        self.assertTrue(self.release.newer_than('1.9.99'));self.assertFalse(self.release.newer_than('1.12.1'))
        self.assertFalse(self.release.newer_than('1.13.0'))
        for value in ('1.2','v1.2.3','1.2.3-beta','１２.１.０','1.2.3/other',None):
            with self.subTest(value=value),self.assertRaises(ValueError):updates.version_tuple(value)

    def test_only_complete_stable_official_release_with_both_digests_is_accepted(self):
        cases=[]
        for key,value in [('draft',True),('prerelease',True),('html_url','https://example.invalid/release'),('assets',[])]:
            item=metadata();item[key]=value;cases.append(item)
        for key,value in [('digest',None),('digest','sha256:bad'),('size',True),('size',0),('size',10**9),('browser_download_url','https://example.invalid/Install.cmd')]:
            item=metadata();item['assets'][0][key]=value;cases.append(item)
        item=metadata();item['assets'].append(item['assets'][0]);cases.append(item)
        for item in cases:
            with self.subTest(item=item),self.assertRaises(ValueError):updates.parse_release(item)

    def test_metadata_is_bounded_and_invalid_json_is_a_readable_error(self):
        for raw in (b'x'*(updates.METADATA_LIMIT+1),b'invalid'):
            with patch.object(updates,'open_url',return_value=Response(raw,updates.API_URL)),self.assertRaises(ValueError):updates.check_latest()
        with patch.object(updates,'open_url',return_value=Response(json.dumps(metadata()).encode(),updates.API_URL)):
            self.assertEqual(updates.check_latest(),self.release)

    def test_https_redirects_cannot_leave_official_hosts_or_use_credentials(self):
        request=urllib.request.Request(self.release.installer.url)
        for url in ('http://github.com/file','https://example.invalid/file','file:///tmp/file','https://name@github.com/file','https://github.com:444/file'):
            with self.subTest(url=url),self.assertRaises(ValueError):
                updates.TrustedRedirects().redirect_request(request,None,302,'',{},url)

    def test_download_writes_verified_offline_pair_with_byte_progress(self):
        progress=[]
        with patch.object(updates,'open_url',side_effect=open_fixture):
            bundle=updates.download(self.release,self.root,lambda done,total:progress.append((done,total)))
        bundle.verify();self.assertEqual(bundle.installer.read_bytes(),INSTALLER);self.assertEqual(bundle.payload.read_bytes(),PAYLOAD)
        self.assertEqual(progress[0],(0,self.release.size));self.assertEqual(progress[-1],(self.release.size,self.release.size))

    def test_existing_downloads_are_never_overwritten(self):
        original=self.root/'Install.cmd';original.write_bytes(b'USER FILE')
        first=self.download();second=self.download()
        self.assertNotEqual(first.directory,second.directory);self.assertEqual(original.read_bytes(),b'USER FILE')

    def test_bad_digest_short_and_oversize_reads_remove_only_new_partial_files(self):
        original=self.root/'original.txt';original.write_text('keep')
        for raw in (b'bad',PAYLOAD[:-1],PAYLOAD+b'bad'):
            def altered(url): return Response(INSTALLER if url.endswith('Install.cmd') else raw,url)
            with patch.object(updates,'open_url',side_effect=altered),self.assertRaises(ValueError):updates.download(self.release,self.root)
            self.assertEqual(list(self.root.iterdir()),[original]);self.assertEqual(original.read_text(),'keep')

    def test_cancellation_during_stream_removes_partial_download_without_touching_existing(self):
        progress=[]
        with patch.object(updates,'open_url',side_effect=open_fixture),self.assertRaises(updates.Cancelled):
            updates.download(self.release,self.root,lambda done,total:progress.append(done),lambda:bool(progress and progress[-1]>len(INSTALLER)))
        self.assertEqual(list(self.root.iterdir()),[])

    def test_cancel_before_start_does_not_create_download_folder(self):
        target=self.root/'not-created'
        with self.assertRaises(updates.Cancelled):updates.download(self.release,target,cancel=lambda:True)
        self.assertFalse(target.exists())

    def test_network_failure_cleans_partial_pair_and_leaves_existing_files(self):
        with patch.object(updates,'open_url',side_effect=TimeoutError),self.assertRaises(TimeoutError):updates.download(self.release,self.root)
        self.assertEqual(list(self.root.iterdir()),[])

    def test_hand_built_unsafe_release_cannot_escape_download_folder(self):
        for release in (replace(self.release,payload=replace(self.release.payload,name='../escape')),
                        replace(self.release,installer=replace(self.release.installer,url='https://example.invalid/Install.cmd'))):
            with self.assertRaises(ValueError),patch.object(updates,'open_url') as opened:updates.download(release,self.root)
            opened.assert_not_called();self.assertEqual(list(self.root.iterdir()),[])

    def test_tampered_finished_download_is_not_executable(self):
        bundle=self.download();bundle.payload.write_bytes(b'changed')
        with self.assertRaises(ValueError):bundle.verify()
        if os.name=='nt':
            with self.assertRaises(ValueError),patch.object(updates.subprocess,'Popen') as run:updates.launch_install(bundle,os.getpid())
            run.assert_not_called()

    def test_helper_quotes_special_paths_waits_without_killing_and_pins_both_files(self):
        bundle=updates.Download(self.release,self.root/"한글 & O'Neil [updates]")
        script=base64.b64decode(updates.install_command(bundle,123,r'C:\Example\MobaQuickConnect.exe')).decode('utf-16le')
        self.assertIn("O''Neil",script);self.assertIn('WaitForExit(45000)',script)
        self.assertIn(self.release.installer.sha256,script);self.assertIn(self.release.payload.sha256,script)
        self.assertIn('CLOUDRAGON_SETUP_PAYLOAD_FILE',script);self.assertNotIn('Stop-Process',script);self.assertNotIn('taskkill',script)
        self.assertIn('$_.Path -eq $old',script)
        with self.assertRaises(ValueError):updates.install_command(bundle,-1)


@unittest.skipUnless(os.name=='nt','Actual Windows PowerShell update handoff required')
class NativeUpdateHandoffTests(unittest.TestCase):
    def test_real_detached_helper_waits_for_parent_then_runs_verified_offline_installer(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)/"한글 & O'Neil [updates]";root.mkdir()
            with patch.object(updates,'open_url',side_effect=open_fixture):bundle=updates.download(updates.parse_release(metadata()),root)
            parent=subprocess.Popen([sys.executable,'-c','import time;time.sleep(1)'])
            process=updates.launch_install(bundle,parent.pid,pause_on_error=False)
            try:
                code=process.wait(timeout=20)
                self.assertEqual(code,0,'; '.join(p.read_text(encoding='utf-8') for p in bundle.directory.glob('update-install-error-*.txt')))
                self.assertEqual((bundle.directory/'installed.marker').read_text().strip(),'success')
                self.assertIsNotNone(parent.poll());bundle.verify()
            finally:
                for child in (process,parent):
                    if child.poll() is None:child.kill()
                    child.wait(timeout=5)
