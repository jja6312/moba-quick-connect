"""Windows Qt duplicate-review clicks through to real synthetic INI writes.

Only process lifecycle calls are stubbed; no user Moba or key content is used.
"""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import argparse
import json
from pathlib import Path
import tempfile
import time
from unittest.mock import patch
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox
import app as ui
import core
import integration
import session_state


def main():
    parser=argparse.ArgumentParser();parser.add_argument('output',type=Path);args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    application=QApplication([]);ui.configure_application(application)
    with tempfile.TemporaryDirectory(prefix='qc-duplicate-') as temporary:
        root=Path(temporary);store=core.Store(root/'pc');store.state['theme']='blue'
        window=ui.MainWindow(store,dry_run=True,no_tray=True)
        window.bind_shared(root/'Connections.mobaquick.zip',create=True)
        window.shared_timer.stop();window.key_status_timer.stop()
        wanted=core.normalize({**core.new_row(core.DEFAULTS),'name':'example-gateway','host':'192.0.2.10',
                               'key_path':r'C:\Example\EagerSync\1keys\shared.pem'})
        old={**wanted,'key_path':r'_CurrentDrive_:\Example\EagerSync\1keys\native.pem'}
        second={**wanted,'user':'native-edited'}
        other=core.normalize({**core.new_row(core.DEFAULTS),'name':'example-server','host':'192.0.2.20'})
        changed={**other,'user':'shared-edit'}
        original=b''.join(core.export_bytes([r]).replace(b'[Bookmarks]',f'[Bookmarks_{i}]'.encode())
                          for i,r in enumerate([old,second,other]))
        ini=root/'Moba.ini';target=integration.Target('MobaXterm.exe',str(ini),str(ini));report=[]
        window.dry_run=False;window.show()
        for action,title in [('replace','공유 변경 적용'),('keep','이 연결 건너뛰기')]:
            ini.write_bytes(original);running=[123];clicks=[]
            window.grid.set_rows([wanted,changed]);window.workspace.applied=[other]
            window.workspace.applied_target=target.to_dict()
            def click():
                dialog=application.activeModalWidget()
                if not isinstance(dialog,QMessageBox):return
                clicks.append(dialog.windowTitle())
                if dialog.windowTitle()=='키 파일 경로 확인':
                    dialog.button(QMessageBox.StandardButton.Ok).click();QTimer.singleShot(0,click)
                else:
                    if action=='replace':
                        dialog.grab().save(str(args.output/'01-duplicate-review.png'))
                        next(b for b in dialog.buttons() if b.text().startswith('Show Details')).click()
                        application.processEvents();dialog.grab().save(str(args.output/'02-all-native-records.png'))
                    next(b for b in dialog.buttons() if b.text()==title).click()
            with patch.object(integration,'find_target',return_value=target), \
                 patch.object(integration,'matching_pids',side_effect=lambda _:running), \
                 patch.object(integration,'request_normal_close',side_effect=lambda _:running.clear()), \
                 patch.object(integration,'restart',side_effect=lambda _:running.append(123)):
                QTimer.singleShot(0,click);window.start_registration([wanted,changed])
                deadline=time.monotonic()+6
                while window.registration_thread is not None and time.monotonic()<deadline:
                    application.processEvents();time.sleep(.01)
            assert window.registration_thread is None and not window.status_error,window.status.text()
            groups=integration.bookmark_groups(ini.read_bytes())
            assert integration.same_connection(groups[session_state.identity(changed)][0].record,changed)
            assert len(groups[session_state.identity(wanted)])==(1 if action=='replace' else 2)
            application.processEvents();window.grab().save(str(args.output/('03-replace-completed.png' if action=='replace' else '04-skip-completed.png')))
            report.append({'action':action,'dialogsClicked':clicks,'completed':True,'otherEditApplied':True,
                           'nativeOccurrences':len(groups[session_state.identity(wanted)]),'status':window.status.text()})
        (args.output/'verification.json').write_text(json.dumps({'syntheticOnly':True,'processLifecycleStubbed':True,
            'actualQtButtonClicks':True,'actualIniWrites':True,'cases':report},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        window.quitting=True;window.close()


if __name__=='__main__':main()
