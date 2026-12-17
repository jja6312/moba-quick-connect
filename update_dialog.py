"""Explicit update checking/downloading without blocking the connection editor."""
import threading
from PySide6.QtCore import Qt, QThread, QTimer, Signal, Slot, QObject, QStandardPaths, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QLabel, QVBoxLayout, QHBoxLayout, QPushButton, QPlainTextEdit, QProgressBar

import core
import updates


class UpdateWorker(QObject):
    result = Signal(object)
    failed = Signal(str)
    progress = Signal(int, int)
    done = Signal()

    def __init__(self, release=None, directory=None):
        super().__init__(); self.release = release; self.directory = directory; self.cancel = threading.Event()

    @Slot()
    def run(self):
        try:
            result = (updates.check_latest() if self.release is None else
                      updates.download(self.release, self.directory, self.progress.emit, self.cancel.is_set))
            updates.check_cancelled(self.cancel.is_set)
            self.result.emit(result)
        except updates.Cancelled:
            self.failed.emit('다운로드를 취소했습니다.')
        except Exception as exc:
            self.failed.emit(updates.error_message(exc))
        finally:
            self.done.emit()


class UpdateDialog(QDialog):
    def __init__(self, parent, install, *, auto_check=True):
        super().__init__(parent)
        self.install = install; self.thread = None; self.worker = None
        self.release = None; self.bundle = None; self.pending = None; self.close_after_cancel = False
        self.setWindowTitle('Moba Quick Connect 업데이트')
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.resize(530, 380); self.setMinimumWidth(440)
        layout = QVBoxLayout(self); layout.setContentsMargins(18, 16, 18, 16); layout.setSpacing(12)
        self.current = QLabel('현재 버전 ' + core.VERSION); layout.addWidget(self.current)
        self.summary = QLabel('새 버전을 확인합니다.'); self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.TextFormat.PlainText); layout.addWidget(self.summary)
        self.notes = QPlainTextEdit(); self.notes.setReadOnly(True); self.notes.setAccessibleName('업데이트 변경 내용')
        self.notes.setMinimumHeight(130); self.notes.hide(); layout.addWidget(self.notes, 1)
        self.progress = QProgressBar(); self.progress.setAccessibleName('업데이트 다운로드 진행률')
        self.progress.hide(); layout.addWidget(self.progress)
        self.location = QLabel(); self.location.setWordWrap(True); self.location.setTextFormat(Qt.TextFormat.PlainText)
        self.location.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.location.hide(); layout.addWidget(self.location)
        layout.addStretch()
        actions = QHBoxLayout(); actions.setSpacing(8)
        self.retry = QPushButton('다시 확인'); self.retry.clicked.connect(self.check); self.retry.hide(); actions.addWidget(self.retry)
        self.folder = QPushButton('다운로드 폴더 열기'); self.folder.clicked.connect(self.open_folder); self.folder.hide(); actions.addWidget(self.folder)
        actions.addStretch()
        self.action = QPushButton('새 버전 다운로드'); self.action.setObjectName('primary')
        self.action.clicked.connect(self.primary); self.action.hide(); actions.addWidget(self.action)
        self.dismiss = QPushButton('닫기'); self.dismiss.clicked.connect(self.reject); actions.addWidget(self.dismiss)
        layout.addLayout(actions)
        if auto_check: QTimer.singleShot(0, self.check)

    @property
    def busy(self):
        return self.thread is not None

    def check(self):
        if self.busy: return
        self.release = None; self.bundle = None
        self.summary.setText('새 버전을 확인하는 중입니다…')
        self.notes.hide(); self.location.hide(); self.folder.hide(); self.action.hide(); self.retry.hide()
        self.progress.setRange(0, 0); self.progress.show()
        self.start(UpdateWorker())

    def start(self, worker):
        self.pending = None; self.close_after_cancel = False; self.dismiss.setText('취소')
        self.worker = worker; self.thread = QThread(self); worker.moveToThread(self.thread)
        self.thread.started.connect(worker.run)
        worker.result.connect(self.received); worker.failed.connect(self.failed); worker.progress.connect(self.show_progress)
        worker.done.connect(worker.deleteLater); worker.done.connect(self.thread.quit)
        self.thread.finished.connect(self.cleaned)
        self.thread.start()

    @Slot(object)
    def received(self, value):
        self.pending = ('result', value)

    @Slot(str)
    def failed(self, message):
        self.pending = ('error', message)

    @Slot(int, int)
    def show_progress(self, done, total):
        self.progress.setRange(0, 100); self.progress.setValue(int(100 * done / total))
        self.progress.setFormat(f'{done / 1048576:.1f} / {total / 1048576:.1f} MB · %p%')

    @Slot()
    def cleaned(self):
        thread = self.thread; self.thread = self.worker = None; thread.deleteLater()
        self.dismiss.setText('닫기'); self.progress.hide()
        if self.close_after_cancel:
            super().reject(); return
        kind, value = self.pending or ('error', '업데이트를 확인하지 못했습니다. 다시 시도하세요.')
        if kind == 'error':
            self.summary.setText(value); self.retry.show(); self.action.hide(); return
        if isinstance(value, updates.Release):
            self.release = value
            if not value.newer_than(core.VERSION):
                self.summary.setText('현재 최신 버전을 사용하고 있습니다.'); self.retry.show(); return
            self.summary.setText(f'{value.version} 새 버전이 있습니다.\n설치 파일과 패키지 {value.size / 1048576:.1f} MB를 다운로드합니다.')
            self.notes.setPlainText(value.notes or '새 버전의 설치 파일을 받을 수 있습니다.'); self.notes.show()
            self.action.setText('새 버전 다운로드'); self.action.show(); self.action.setFocus()
        else:
            self.bundle = value
            self.summary.setText(f'{value.release.version} 다운로드 완료\n설치하면 현재 입력을 이 PC에 보관하고 앱을 종료한 뒤 새 버전으로 다시 엽니다.')
            self.location.setText('저장 위치\n' + str(value.directory)); self.location.show()
            self.folder.show(); self.action.setText('설치하고 다시 열기'); self.action.show(); self.action.setFocus()

    def primary(self):
        if self.busy: return
        if self.bundle:
            try:
                if self.install(self.bundle): self.accept()
            except (OSError, ValueError) as exc:
                self.summary.setText(str(exc)); self.action.hide(); self.retry.show()
            return
        if self.release and self.release.newer_than(core.VERSION):
            directory = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
            if not directory:
                self.summary.setText('다운로드 폴더를 찾지 못했습니다. Windows 다운로드 폴더를 확인하세요.'); return
            self.action.hide(); self.retry.hide(); self.notes.hide()
            self.summary.setText(f'{self.release.version} 다운로드 중…'); self.progress.setRange(0, 100); self.progress.setValue(0); self.progress.show()
            self.start(UpdateWorker(self.release, directory))

    def open_folder(self):
        if self.bundle and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.bundle.directory))):
            self.summary.setText('다운로드 폴더를 열지 못했습니다. 아래 저장 위치에서 Install.cmd를 실행하세요.')

    def reject(self):
        if self.busy:
            self.close_after_cancel = True; self.worker.cancel.set()
            self.summary.setText('취소하는 중입니다…'); self.dismiss.setText('취소 중'); return
        super().reject()

    def closeEvent(self, event):
        if self.busy:
            self.reject(); event.ignore()
        else: super().closeEvent(event)
