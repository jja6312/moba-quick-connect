"""Actual Qt Moba-import previews; all connections and paths are synthetic."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import argparse
from pathlib import Path
import tempfile
from PySide6.QtWidgets import QApplication
import app as ui
import core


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
        old = core.normalize({**core.new_row(core.DEFAULTS), 'name': 'app-server', 'host': '192.0.2.10',
                              'key_path': r'C:\Keys\project.pem'})
        incoming = {**old, 'name': 'app-server-new', 'user': 'operator', 'port': '2222',
                    'key_path': r'D:\SharedKeys\project.pem', 'bastion_host': '198.51.100.5',
                    'bastion_user': 'jump', 'bastion_port': '22'}
        window.grid.set_rows([old])
        source = root/'MobaXterm.ini'
        source.write_bytes(core.export_bytes([incoming]))
        window.show();application.processEvents()
        window.grab().save(str(args.output/'01-import-entry.png'))
        preview = ui.MobaImportDialog(window, source)
        preview.show();application.processEvents()
        preview.grab().save(str(args.output/'02-missing-mode.png'))
        preview.mode.setCurrentIndex(1);application.processEvents()
        preview.grab().save(str(args.output/'03-overwrite-mode.png'))
        preview.reject()
        conflict = ui.MobaConflictDialog(incoming, [(0, old)], window)
        conflict.show();application.processEvents()
        conflict.grab().save(str(args.output/'04-duplicate-comparison.png'))
        conflict.reject()
        window.theme_picker.setCurrentIndex(window.theme_picker.findData('light'))
        conflict.show();application.processEvents()
        conflict.grab().save(str(args.output/'05-duplicate-light.png'))
        conflict.reject()
        window.resize(760, 420);application.processEvents()
        window.grab().save(str(args.output/'06-minimum-window.png'))
        window.shared_timer.stop();window.quitting = True;window.close()


if __name__ == '__main__':
    main()
