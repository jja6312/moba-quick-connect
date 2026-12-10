"""Actual Windows Qt captures: synthetic PC-A paths resolved on synthetic PC-B."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import argparse
from pathlib import Path
import tempfile
from PySide6.QtWidgets import QApplication, QToolTip
from PySide6.QtCore import QPoint
import app as ui
import core


def main():
    parser=argparse.ArgumentParser();parser.add_argument('output',type=Path);args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    application=QApplication([]);ui.configure_application(application)
    with tempfile.TemporaryDirectory(prefix='qc-nextcloud-') as temporary:
        root=Path(temporary);eager=root/'PC-B'/'Nextcloud'/'EagerSync'/'EagerSync';key=eager/'1keys'/'example.pem'
        key.parent.mkdir(parents=True);key.write_bytes(b'SYNTHETIC KEY')
        store=core.Store(root/'pc');store.state['eagersync_root']=str(eager)
        store.profile['SSH']['key_path']=r'Z:\NextCloud\EagerSync\1keys\example.pem'
        window=ui.MainWindow(store,dry_run=True,no_tray=True)
        window.shared_timer.stop();window.key_status_timer.stop()
        window.bind_shared(root/'Connections.mobaquick.zip',create=True)
        rows=[core.new_row(store.profile) for _ in range(6)]
        for index,name in enumerate(('mapped-from-PC-A','missing-in-this-PC','mapped-bastion')):
            rows[index].update(name=name,host=f'192.0.2.{10+index}',key_path=r'Z:\NextCloud\EagerSync\1keys\example.pem')
        rows[1]['key_path']=r'Z:\NextCloud\EagerSync\1keys\missing.pem'
        rows[2].update(bastion_host='192.0.2.99',bastion_key_path=r'Z:\NextCloud\EagerSync\1keys\example.pem')
        window.grid.set_rows(rows);window.grid.toggle_bastion(2);window.grid.setCurrentCell(0,5);window.show()
        def capture(name):
            application.processEvents();window.grab().save(str(args.output/name))
        capture('01-current-pc-paths.png')
        rect=window.grid.visualItemRect(window.grid.item(0,5))
        QToolTip.showText(window.grid.viewport().mapToGlobal(QPoint(rect.left()-230,rect.bottom()+5)),window.grid.item(0,5).toolTip(),window.grid)
        application.processEvents()
        tooltip=next((w for w in application.topLevelWidgets() if w.metaObject().className()=='QTipLabel'),None)
        if tooltip:tooltip.grab().save(str(args.output/'02-common-location-tooltip.png'))
        QToolTip.hideText()
        window.select_page(1);capture('03-eagersync-settings.png')
        window.theme_picker.setCurrentIndex(window.theme_picker.findData('light'));capture('04-light-settings.png')
        window.resize(760,420);capture('05-minimum-settings.png')
        window.select_page(0);capture('06-minimum-grid.png')
        window.resize(860,520);window.theme_picker.setCurrentIndex(window.theme_picker.findData('blue'))
        bad=str(eager.joinpath(*(['EagerSync']*6),'1keys','example.pem'))
        rows=window.grid.rows();rows[0].update(name='recovered-duplicate',key_path=bad)
        rows[2]['bastion_key_path']=bad;window.grid.set_rows(rows)
        capture('07-recovered-prefix.png')
        rect=window.grid.visualItemRect(window.grid.item(0,5))
        QToolTip.showText(window.grid.viewport().mapToGlobal(QPoint(rect.left()-230,rect.bottom()+5)),window.grid.item(0,5).toolTip(),window.grid)
        application.processEvents()
        tooltip=next((w for w in application.topLevelWidgets() if w.metaObject().className()=='QTipLabel'),None)
        if tooltip:tooltip.grab().save(str(args.output/'08-recovery-tooltip.png'))
        QToolTip.hideText()
        # First save adopts the repaired paths after retaining the original draft.
        # The deliberately missing row remains for the red-path capture above.
        window.grid.item(2,5).setText(str(key))
        for _ in range(12):
            window.refresh_key_status();assert window.save_shared()
            for row in window.grid.rows()[:3]:
                assert row['key_path']==str(key)
            assert window.grid.rows()[2]['bastion_key_path']==str(key)
        capture('09-after-repeated-save.png')
        window.quitting=True;window.close()


if __name__=='__main__':main()
