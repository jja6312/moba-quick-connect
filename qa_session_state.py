"""Actual Qt captures using synthetic connections only."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import argparse
from pathlib import Path
import tempfile
from PySide6.QtWidgets import QApplication, QMessageBox
from PySide6.QtCore import QTimer
import app as ui
import core
import session_state
import integration


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    application = QApplication([])
    ui.configure_application(application)
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        store = core.Store(root/'pc')
        window = ui.MainWindow(store, dry_run=True, no_tray=True)
        window.bind_shared(root/'Connections.mobaquick.zip', create=True)
        rows = [core.normalize({**core.new_row(core.DEFAULTS), 'name': name, 'host': host})
                for name, host in [('app-server', '192.0.2.10'), ('archive-server', '192.0.2.20'), ('db-server', '192.0.2.30')]]
        window.grid.set_rows(rows)
        session_state.save_disabled(store, window.workspace.path, {session_state.identity(rows[1])})
        window.grid.refresh_states()
        window.grid.setCurrentCell(2, 0)
        window.show();application.processEvents()
        window.grab().save(str(args.output/'01-paused-connections.png'))
        window.resize(760, 420);application.processEvents()
        window.grab().save(str(args.output/'02-minimum-window.png'))
        window.theme_picker.setCurrentIndex(window.theme_picker.findData('light'))
        application.processEvents()
        window.grab().save(str(args.output/'03-light-paused.png'))
        def capture_warning(filename='04-key-path-warning.png'):
            dialog = application.activeModalWidget()
            if isinstance(dialog, QMessageBox):
                dialog.grab().save(str(args.output/filename))
                dialog.reject()
        QTimer.singleShot(100, capture_warning)
        window.review_key_paths([{**rows[0], 'key_path': r'C:\Example\missing-target.pem',
                                  'bastion_host': '192.0.2.99', 'bastion_user': 'opc', 'bastion_port': '22',
                                  'bastion_key_path': r'C:\Example\missing-jump.pem'}])
        old={**rows[0], 'user':'native-edited'}
        record=next(iter(integration.bookmark_records(core.export_bytes([old])).values()))
        conflict=integration.BookmarkConflict(rows[0],rows[0],record)
        QTimer.singleShot(100,lambda: capture_warning('05-moba-conflict-review.png'))
        window.review_moba_conflict(conflict)
        window.shared_timer.stop();window.quitting = True;window.close()


if __name__ == '__main__':
    main()
