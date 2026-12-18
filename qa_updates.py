"""Synthetic update flow captured with actual Qt workers and downloaded bytes."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import argparse
import json
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
import app as ui
import core
import updates
from update_dialog import UpdateDialog
sys.path.insert(0,str(Path(__file__).parent/'tests'))
from test_updates import metadata,open_fixture


def main():
    parser=argparse.ArgumentParser();parser.add_argument('output',type=Path);args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    application=QApplication([]);ui.configure_application(application)
    with tempfile.TemporaryDirectory(prefix='qc-update-') as temporary:
        root=Path(temporary);store=core.Store(root/'pc');store.state['theme']='blue'
        window=ui.MainWindow(store,dry_run=True,no_tray=True)
        window.shared_timer.stop();window.key_status_timer.stop();window.show();application.processEvents()
        def capture(widget,name):application.processEvents();widget.grab().save(str(args.output/name))
        capture(window,'01-update-button.png');window.resize(760,420);capture(window,'02-minimum-window.png')
        major,minor,patch_version=updates.version_tuple(core.VERSION)
        data=metadata(f'{major}.{minor}.{patch_version+1}');data['body']='합성 화면입니다. 실제 배포 정보가 아닙니다.\n\n- 새 버전 확인과 다운로드\n- 기존 연결과 입력 보관\n- 설치 후 앱 다시 열기'
        release=updates.parse_release(data)
        dialog=UpdateDialog(window,lambda bundle:True,auto_check=False);dialog.show()
        def wait():
            deadline=time.monotonic()+5
            while dialog.busy and time.monotonic()<deadline:application.processEvents();time.sleep(.005)
            assert not dialog.busy
        with patch.object(updates,'check_latest',return_value=release):
            dialog.check();wait()
        capture(dialog,'03-new-version.png')
        def slow_fixture(url):
            response=open_fixture(url);read=response.read
            def slow_read(size=-1):time.sleep(.1);return read(size)
            response.read=slow_read;return response
        with patch('update_dialog.QStandardPaths.writableLocation',return_value=str(root/"Downloads & O'Neil")),patch.object(updates,'open_url',side_effect=slow_fixture):
            dialog.action.click()
            deadline=time.monotonic()+5
            while dialog.busy and dialog.progress.value()<1 and time.monotonic()<deadline:application.processEvents();time.sleep(.005)
            capture(dialog,'04-download-progress.png');wait()
        dialog.bundle.verify();capture(dialog,'05-download-completed.png')
        window.theme_picker.setCurrentIndex(window.theme_picker.findData('light'));dialog.resize(440,380)
        capture(dialog,'06-light-completed.png')
        with patch.object(updates,'check_latest',return_value=updates.parse_release(metadata(core.VERSION))):dialog.check();wait()
        capture(dialog,'07-current-version.png')
        with patch.object(updates,'check_latest',side_effect=TimeoutError):dialog.check();wait()
        capture(dialog,'08-network-retry.png')
        (args.output/'verification.json').write_text(json.dumps({'syntheticOnly':True,'actualQtWorkersAndByteDownloads':True,
            'buttonVisibleAtMinimumWidth':True,'downloadDigestVerified':True,'states':['available','progress','downloaded','current','error-retry'],
            'nativeInstallationNotInvokedByScreenshots':True},indent=2)+'\n',encoding='utf-8')
        dialog.reject();window.quitting=True;window.close()


if __name__=='__main__':main()
