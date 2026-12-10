"""Literal key-path input and file browsing. No aliases or key-content reads."""
from pathlib import Path

from PySide6.QtCore import QEvent, QTimer, Qt, Signal
from PySide6.QtWidgets import QApplication, QFileDialog, QHBoxLayout, QLineEdit, QPushButton, QStyle, QWidget

import core
import themes


class KeyPicker(QWidget):
    advance = Signal()
    finished = Signal()

    def __init__(self, parent=None, *, table_editor=False):
        super().__init__(parent)
        self.browsing = self.closed = False
        self.table_editor = table_editor
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.path_edit = QLineEdit(self)
        self.path_edit.setMinimumWidth(0)
        self.path_edit.setPlaceholderText('키 파일 전체 경로')
        self.path_edit.setAccessibleName('키 파일 경로')
        row.addWidget(self.path_edit, 1)
        self.browse_button = QPushButton(self)
        self.browse_button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DirOpenIcon))
        self.browse_button.setAccessibleName('키 파일 찾아보기')
        self.browse_button.setToolTip('키 파일 찾아보기')
        self.browse_button.setFixedWidth(32)
        self.browse_button.clicked.connect(self.browse)
        row.addWidget(self.browse_button)
        self.setFocusProxy(self.path_edit)
        self.validation_timer = QTimer(self)
        self.validation_timer.setSingleShot(True)
        self.validation_timer.setInterval(180)
        self.validation_timer.timeout.connect(self.refresh_validation)
        self.path_edit.textChanged.connect(lambda _: self.validation_timer.start())
        self.path_edit.editingFinished.connect(self.refresh_validation)
        self.path_edit.installEventFilter(self)
        self.browse_button.installEventFilter(self)

    def setAccessibleName(self, name):
        super().setAccessibleName(name)
        self.path_edit.setAccessibleName(name)

    def text(self):
        return self.path_edit.text()

    def setText(self, text):
        self.path_edit.setText(str(text))
        self.validation_timer.stop()
        self.refresh_validation()

    def refresh_validation(self):
        if self.closed:
            return
        issue = core.key_path_issue(self.text())
        self.path_edit.setProperty('keyPathInvalid', bool(issue))
        self.path_edit.setStyleSheet('color: ' + themes.color(self, '#ff6b6b').name() + ';' if issue else '')
        tooltip = (issue + '\n\n' if issue else '') + core.key_path_tooltip(self.text())
        self.path_edit.setToolTip(tooltip)
        self.path_edit.setAccessibleDescription(issue)
        self.setToolTip(tooltip)

    def browse(self):
        self.browsing = True
        try:
            path, _ = QFileDialog.getOpenFileName(self, '키 파일 선택', core.key_path_value(self.text()), '모든 파일 (*)')
            if path:
                self.setText(str(Path(path)))
        finally:
            self.browsing = False
            self.path_edit.setFocus()

    def eventFilter(self, watched, event):
        if self.table_editor:
            if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.modifiers():
                self.advance.emit()
                return True
            if event.type() == QEvent.Type.FocusOut:
                QTimer.singleShot(0, self.finish_if_outside)
        return super().eventFilter(watched, event)

    def finish_if_outside(self):
        if self.closed or self.browsing:
            return
        try:
            focus = QApplication.focusWidget()
            if focus != self and (focus is None or not self.isAncestorOf(focus)):
                self.finished.emit()
        except RuntimeError:
            pass
