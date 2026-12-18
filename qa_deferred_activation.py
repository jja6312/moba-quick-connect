"""Qt-to-file proof with synthetic sessions and simulated Moba process calls."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import argparse
import json
from pathlib import Path
import tempfile
import time
from unittest.mock import patch
from PySide6.QtWidgets import QApplication, QMessageBox
import app as ui
import core
import integration
import session_state


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    output = parser.parse_args().output
    output.mkdir(parents=True, exist_ok=True)
    application = QApplication([]); ui.configure_application(application)
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary); store = core.Store(root/'pc')
        window = ui.MainWindow(store, dry_run=True, no_tray=True)
        window.bind_shared(root/'Connections.mobaquick.zip', create=True)
        window.shared_timer.stop(); window.key_status_timer.stop()
        rows = [core.normalize({**core.new_row(core.DEFAULTS), 'name':name, 'host':f'192.0.2.{10+i}'})
                for i,name in enumerate(('app-server','archive-server','db-server'))]
        window.grid.set_rows(rows); window.save_shared(manual=True)
        ini = root/'Moba.ini'; original = core.export_bytes(rows).replace(b'MobaFont%10',b'MobaFont%15')
        ini.write_bytes(original); target = integration.Target('MobaXterm.exe',str(ini),str(ini))
        window.workspace.applied = rows; window.workspace.applied_target = target.to_dict()
        window.dry_run = False; running = [123]
        window.show(); application.processEvents()
        def capture(name):
            application.processEvents(); window.grab().save(str(output/name))
        def wait():
            deadline = time.monotonic()+10
            while window.registration_thread is not None and time.monotonic()<deadline:
                application.processEvents(); time.sleep(.01)
            assert window.registration_thread is None and not window.status_error, window.status.text()
        with patch.object(integration,'find_target',return_value=target), \
             patch.object(integration,'matching_pids',side_effect=lambda _:running), \
             patch.object(integration,'request_normal_close',side_effect=lambda _:running.clear()) as closed, \
             patch.object(integration,'restart',side_effect=lambda _:running.append(123)) as restarted, \
             patch.object(integration,'open_session') as opened, \
             patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes):
            capture('01-before.png')
            window.grid.verticalHeader().toggles[1].click()
            assert ini.read_bytes()==original
            closed.assert_not_called(); restarted.assert_not_called(); opened.assert_not_called()
            capture('02-inactive-choice-pending.png')
            window.bulk_action.click(); wait()
            closed.assert_called_once(); restarted.assert_called_once(); opened.assert_not_called()
            assert session_state.identity(rows[1]) not in integration.bookmark_records(ini.read_bytes())
            capture('03-inactive-applied.png')
            before = ini.read_bytes()
            window.grid.verticalHeader().toggles[1].click()
            assert ini.read_bytes()==before; opened.assert_not_called()
            assert closed.call_count==1 and restarted.call_count==1
            capture('04-reactivation-pending.png')
            window.bulk_action.click(); wait()
            opened.assert_called_once_with(target,rows[1])
            assert integration.bookmark_records(ini.read_bytes())==integration.bookmark_records(original)
            capture('05-reactivation-applied.png')
            proof={'version':core.VERSION,'syntheticSessionsOnly':True,'actualQtCheckboxAndApplyButton':True,
                   'nativeProcessCloseRestartAndOpenSimulated':True,'nativeFileActuallyReconciled':True,
                   'togglePreservedNativeBytesAndMadeNoProcessCalls':True,
                   'applyRemovedDisabledRecordAndArchivedOptions':True,'reactivationWaitedForApply':True,
                   'reactivationRestoredNativeOptions':True,'closeRequests':closed.call_count,
                   'restartRequests':restarted.call_count,'sessionOpenRequests':opened.call_count,
                   'actualMobaProcessOrUserPcInstallationTested':False,'screenCount':5}
            (output/'verification.json').write_text(json.dumps(proof,indent=2)+'\n',encoding='utf-8')
        window.quitting=True; window.close(); application.processEvents()


if __name__=='__main__':
    main()
