"""Capture real Qt path validation with synthetic files, no native desktop input."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import argparse
from pathlib import Path
import tempfile
from PySide6.QtWidgets import QApplication
import app as ui
import core
from key_picker import KeyPicker


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    args = parser.parse_args(); args.output.mkdir(parents=True, exist_ok=True)
    application = QApplication([]); ui.configure_application(application)
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary); key = root/'valid-server.pem'; key.write_bytes(b'SYNTHETIC KEY')
        store = core.Store(root/'pc'); window = ui.MainWindow(store, dry_run=True, no_tray=True)
        rows = window.grid.rows()
        for index, name in enumerate(('valid-path', 'missing-ssh-key', 'missing-bastion-key')):
            rows[index].update(name=name, host=f'192.0.2.{10 + index}', key_path=str(key))
        rows[1]['key_path'] = r'C:\Example\missing-target.pem'
        rows[2].update(bastion_host='192.0.2.99', bastion_key_path=r'C:\Example\missing-jump.pem')
        window.grid.set_rows(rows); window.grid.setCurrentCell(2, 5); window.show()
        def capture(name):
            application.processEvents();window.grab().save(str(args.output/name))
        capture('01-invalid-paths.png')
        window.grid.toggle_bastion(2);capture('02-expanded-bastion.png')
        window.resize(760,420);capture('03-minimum-window.png')
        window.resize(860,552)
        window.theme_picker.setCurrentIndex(window.theme_picker.findData('light'));capture('04-light-paths.png')
        window.theme_picker.setCurrentIndex(window.theme_picker.findData('amber'));capture('05-amber-selection.png')
        window.theme_picker.setCurrentIndex(window.theme_picker.findData('purple'))
        window.grid.editItem(window.grid.item(2,5));application.processEvents()
        picker=next(p for p in window.grid.viewport().findChildren(KeyPicker) if p.isVisible() and not p.closed)
        picker.refresh_validation();capture('06-path-editor.png');window.grid.commit_editor()
        window.select_page(1)
        window.settings_form.fields['key_path'].setText(r'C:\Example\missing-target.pem')
        window.settings_form.fields['bastion_key_path'].setText(r'C:\Example\missing-jump.pem')
        window.settings_form.jump.setChecked(True);window.settings_form.jump_expand.setChecked(True)
        capture('07-settings-paths.png')
        window.settings_form.fields['key_path'].setText(str(key))
        window.grid.item(2,5).setText(str(key));window.refresh_key_status();capture('08-corrected-path.png')
        window.quitting=True;window.close()


if __name__ == '__main__':
    main()
