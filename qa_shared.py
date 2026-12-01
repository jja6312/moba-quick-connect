"""Render the real shared-file UI using disposable synthetic documents."""
import argparse
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from pathlib import Path
import tempfile
from PySide6.QtWidgets import QApplication
import app as ui
import core
import shared_file


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    application = QApplication([])
    ui.configure_application(application)
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        store = core.Store(root / 'pc')
        store.state['moba_exe'] = r'C:\Programs\MobaXterm.exe'
        window = ui.MainWindow(store, dry_run=True, no_tray=True)
        window.show()
        def capture(name):
            application.processEvents()
            assert window.width() in (760, 860), window.width()
            window.grab().save(str(args.output / name))
        capture('01-choose-shared-file.png')
        window.bind_shared(root / 'Connections.mobaquick.zip', create=True)
        capture('02-empty-document.png')
        rows = [core.normalize({**core.new_row(core.DEFAULTS), 'name': 'server-' + str(i),
                               'host': '192.0.2.' + str(10 + i), 'bastion_host': '198.51.100.10'})
                for i in range(1, 5)]
        window.grid.set_rows(rows)
        window.save_shared()
        capture('03-shared-saved.png')
        window.grid.toggle_bastion(0)
        capture('04-shared-bastion.png')
        window.grid.item(0, 1).setText('192.0.2.31')
        remote = [dict(r) for r in rows]
        remote[0]['host'] = '192.0.2.32'
        window.workspace.path.write_bytes(shared_file.pack(remote, {}, {}))
        window.save_shared()
        capture('05-conflict-preserved.png')
        window.resize(760, 420)
        capture('06-minimum-window.png')
        window.resize(860, 520)
        window.theme_picker.setCurrentIndex(window.theme_picker.findData('light'))
        capture('07-shared-light.png')
        window.shared_timer.stop()
        window.quitting = True
        window.close()


if __name__ == '__main__':
    main()
