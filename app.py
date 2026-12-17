"""Moba Quick Connect: keyboard-first connection table and reusable defaults."""
from __future__ import annotations

import argparse
import copy
import csv
import os
from pathlib import Path
import re
import sys

from PySide6.QtCore import Qt, QTimer, QSize, QRect, QPoint, QEvent, QObject, QThread, Signal, Slot, QPersistentModelIndex
from PySide6.QtGui import QColor, QCursor, QFont, QFontDatabase, QIcon, QKeySequence, QPainter, QPalette, QPen, QPixmap, QPolygon, QShortcut
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
    QColorDialog, QFileDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QInputDialog,
    QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QStyledItemDelegate,
    QStyle, QSystemTrayIcon, QTableWidget, QTableWidgetItem, QTableWidgetSelectionRange, QVBoxLayout, QWidget)

import core
import fill as spreadsheet_fill
import integration
import portable
import themes
import shared_file
import moba_import
import session_state
import updates
from windows import ScopedHotkey, discover_moba, reveal_window
from key_picker import KeyPicker

KEY_ISSUE_ROLE = int(Qt.ItemDataRole.UserRole) + 42
GATEWAY_KEY_ISSUE_ROLE = int(Qt.ItemDataRole.UserRole) + 43
KEY_LOCAL_PATH_ROLE = int(Qt.ItemDataRole.UserRole) + 44


STYLE = """
* {font-family:'Segoe UI','Malgun Gothic';font-size:13px;color:#eeecf7;}
QMainWindow,QDialog {background:#1c1b29;}
QWidget#page {background:#1c1b29;}
QWidget#sidebar {background:#191824;border-right:1px solid #343143;}
QFrame#card {background:#232132;border:1px solid #363345;border-radius:10px;}
QLabel {background:transparent;}
QLabel#title {font-size:18px;font-weight:650;}
QLabel#brand {font-size:16px;font-weight:650;}
QLabel#muted {color:#a7a2bd;font-size:12px;}
QLabel#eyebrow {color:#b296ff;font-size:11px;font-weight:600;}
QLabel#status {color:#b6b0ca;font-size:12px;padding:5px 0;}
QLineEdit,QComboBox {background:#171621;border:1px solid #3b374e;border-radius:9px;
padding:5px 9px;selection-background-color:#7251c9;min-height:19px;}
QLineEdit:focus,QComboBox:focus {border:1px solid #aa7aff;background:#1c192b;}
QLineEdit:disabled {color:#696477;background:#1d1b28;}
QComboBox::drop-down {border:none;width:26px;}
QComboBox QAbstractItemView {background:#262235;selection-background-color:#493667;border:1px solid #494059;}
QPushButton {background:#2b263f;border:1px solid #403650;border-radius:7px;padding:6px 11px;}
QPushButton:hover {background:#382f4e;border-color:#7b5da7;}
QPushButton:pressed {background:#49375f;}
QPushButton:disabled {color:#706a82;background:#24202f;border-color:#302a3c;}
QPushButton#primary {background:#a475fb;color:#171024;border:none;font-weight:650;min-height:20px;}
QPushButton#primary:hover {background:#b28bff;}
QPushButton#tab {background:transparent;color:#a8a1ba;border:none;border-radius:6px;padding:6px 12px;}
QPushButton#tab:checked {background:#39304f;color:#c9adff;}
QPushButton#quiet {background:transparent;border:none;color:#b6a8d4;padding:6px 9px;}
QPushButton#quiet:hover {background:#2e273f;}
QListWidget {background:transparent;border:none;outline:none;}
QListWidget::item {padding:12px;border-radius:9px;margin:2px 0;color:#beb6d3;}
QListWidget::item:selected {background:#302641;color:#d0b3ff;}
QListWidget::item:hover {background:#282235;}
QCheckBox {spacing:9px;background:transparent;}
QCheckBox::indicator {width:17px;height:17px;border:1px solid #655779;border-radius:5px;background:#171621;}
QCheckBox::indicator:checked {background:#a475fb;border-color:#a475fb;image:none;}
QTableWidget {background:#1d1b29;alternate-background-color:#23202f;gridline-color:#373142;
border:1px solid #3d344d;border-radius:11px;selection-background-color:#483263;selection-color:#faf4ff;outline:none;}
QTableWidget::item {padding:4px;border:0;}
QTableWidget::item:selected {background:#493367;}
QTableWidget QLineEdit {border:1px solid #b68aff;border-radius:2px;padding:2px;}
QHeaderView::section {background:#2a2439;color:#bfb1d4;border:0;border-right:1px solid #3b314a;
border-bottom:1px solid #42354f;padding:6px;}
QTableCornerButton::section {background:#2a2439;border:0;}
QScrollArea {border:none;background:transparent;}
QScrollBar:vertical {background:transparent;width:9px;margin:2px;}
QScrollBar:horizontal {background:#1d1b29;height:10px;margin:2px;}
QScrollBar::handle {background:#50435f;border-radius:4px;min-height:24px;min-width:24px;}
QScrollBar::add-line,QScrollBar::sub-line {height:0;width:0;}
QMenu {background:#262132;border:1px solid #4b3d5b;border-radius:8px;padding:6px;}
QMenu::item {padding:8px 24px;}
QMenu::item:selected {background:#44305e;}
QToolTip {background:#30263e;color:#e9dcff;border:1px solid #61477d;padding:6px;}
"""


def configure_application(app):
    if app.platformName() == "offscreen" and os.name == "nt":
        # Qt's offscreen Windows plugin does not enumerate system fonts.
        for name in ("segoeui.ttf", "segoeuib.ttf", "malgun.ttf", "malgunbd.ttf"):
            path = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / name
            if path.is_file():
                QFontDatabase.addApplicationFont(str(path))
    app.setStyle("Fusion")
    palette = QPalette()
    for role, value in ((QPalette.ColorRole.Window, "#232132"), (QPalette.ColorRole.WindowText, "#eeecf7"),
                        (QPalette.ColorRole.Base, "#1d1b29"), (QPalette.ColorRole.AlternateBase, "#23202f"),
                        (QPalette.ColorRole.Text, "#eeecf7"), (QPalette.ColorRole.Button, "#2b263f"),
                        (QPalette.ColorRole.ButtonText, "#eeecf7"), (QPalette.ColorRole.Highlight, "#493367"),
                        (QPalette.ColorRole.HighlightedText, "#faf4ff")):
        palette.setColor(role, QColor(value))
    app.setPalette(palette)
    app.setFont(QFont("Malgun Gothic", 10))
    app.setStyleSheet(STYLE)
    themes.apply(app, STYLE)


def icon():
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor("#a475fb"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(1, 1, 62, 62, 18, 18)
    painter.setPen(QPen(QColor("#1c112e"), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.drawLine(18, 22, 29, 32)
    painter.drawLine(29, 32, 18, 42)
    painter.drawLine(35, 42, 47, 42)
    painter.end()
    return QIcon(pixmap)


def label(text, name=None):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if name:
        widget.setObjectName(name)
    return widget


def button(text, callback=None, name=None):
    widget = QPushButton(text)
    if name:
        widget.setObjectName(name)
    if callback:
        widget.clicked.connect(callback)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    return widget


def line(placeholder=""):
    widget = QLineEdit()
    widget.setPlaceholderText(placeholder)
    widget.setClearButtonEnabled(True)
    return widget


def card():
    widget = QFrame()
    widget.setObjectName("card")
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(12, 10, 12, 10)
    layout.setSpacing(8)
    return widget, layout


class ConnectionForm(QWidget):
    def __init__(self, parent=None, *, address_widgets=None):
        super().__init__(parent)
        self.kind = "SSH"
        self.fields = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        outer.setAlignment(Qt.AlignmentFlag.AlignTop)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(4)
        entries = [("name", "연결 이름", "비워두면 IP로 자동 생성"), ("folder", "저장 폴더", "Quick Connect")]
        if address_widgets:
            entries += [("host", "접속 IP", ""), ("protocol", "방식", "")]
        entries += [("user", "사용자", "opc"), ("port", "포트", "22")]
        for index, (key, title, hint) in enumerate(entries):
            row, col = divmod(index, 2)
            grid.addWidget(label(title, "muted"), row * 2, col)
            widget = address_widgets[("host", "protocol").index(key)] if key in ("host", "protocol") else line(hint)
            widget.setAccessibleName(title)
            if key in ("name", "host"):
                widget.editingFinished.connect(lambda widget=widget: widget.setText(widget.text().strip()))
            if key not in ("host", "protocol"):
                self.fields[key] = widget
            grid.addWidget(widget, row * 2 + 1, col)
        grid.setColumnStretch(0, 3)
        grid.setColumnStretch(1, 2)
        outer.addLayout(grid)
        self.key_widget = QWidget()
        key_layout = QVBoxLayout(self.key_widget)
        key_layout.setContentsMargins(0, 0, 0, 0)
        key_layout.setSpacing(4)
        key_layout.addWidget(label("SSH 키", "muted"))
        self.fields["key_path"] = KeyPicker(self)
        self.fields["key_path"].setAccessibleName("SSH 키 경로")
        key_layout.addWidget(self.fields["key_path"])
        outer.addWidget(self.key_widget)
        self.jump = QCheckBox("Bastion 사용")
        self.jump.setAccessibleName("Bastion 사용")
        jump_header = QHBoxLayout()
        jump_header.addWidget(self.jump)
        jump_header.addStretch(1)
        self.jump_expand = button("Bastion 펼치기", name="quiet")
        self.jump_expand.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_ArrowRight))
        self.jump_expand.setCheckable(True)
        jump_header.addWidget(self.jump_expand)
        outer.addLayout(jump_header)
        self.jump_panel = QFrame()
        jump_grid = QGridLayout(self.jump_panel)
        jump_grid.setContentsMargins(0, 4, 0, 0)
        jump_grid.setHorizontalSpacing(10)
        jump_grid.setVerticalSpacing(4)
        for index, (key, title, hint) in enumerate((
            ("bastion_host", "Bastion 호스트", "IP 또는 호스트"),
            ("bastion_port", "Bastion 포트", "22"),
            ("bastion_user", "Bastion 사용자", "opc"),
            ("bastion_key_path", "Bastion 키", "키 파일 경로"))):
            r, c = divmod(index, 2)
            jump_grid.addWidget(label(title, "muted"), r * 2, c)
            self.fields[key] = KeyPicker(self) if key == "bastion_key_path" else line(hint)
            self.fields[key].setAccessibleName(title)
            if key == "bastion_key_path":
                jump_grid.addWidget(self.fields[key], r * 2 + 1, c)
            else:
                jump_grid.addWidget(self.fields[key], r * 2 + 1, c)
        outer.addWidget(self.jump_panel)
        self.fields["bastion_host"].editingFinished.connect(lambda: self.fields["bastion_host"].setText(self.fields["bastion_host"].text().strip()))
        self.jump_expand.toggled.connect(self.jump_panel.setVisible)
        self.jump_expand.toggled.connect(lambda expanded: self.jump_expand.setText("Bastion 접기" if expanded else "Bastion 펼치기"))
        self.jump_expand.toggled.connect(lambda expanded: self.jump_expand.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_ArrowDown if expanded else QStyle.StandardPixmap.SP_ArrowRight)))
        self.jump.toggled.connect(self.jump_expand.setChecked)
        self.jump_panel.hide()

    def pick_key(self, key):
        self.fields[key].browse()

    def set_row(self, row):
        self.kind = row.get("protocol", "SSH")
        for key, widget in self.fields.items():
            value = row.get(key, "")
            widget.setText(core.key_path_value(value) if key in portable.KEY_FIELDS else str(value))
        self.key_widget.setVisible(self.kind == "SSH")
        self.jump.blockSignals(True)
        self.jump.setChecked(bool(row.get("bastion_host")))
        self.jump.blockSignals(False)
        self.jump_expand.setChecked(False)

    def get_row(self):
        result = {key: widget.text().strip() for key, widget in self.fields.items()}
        result["protocol"] = self.kind
        if not self.jump.isChecked():
            result["bastion_host"] = ""
        return result


class ProtocolDelegate(QStyledItemDelegate):
    def eventFilter(self, editor, event):
        if isinstance(editor, KeyPicker):
            return False  # Composite editor owns its child focus events.
        if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.modifiers():
            table = self.parent()
            row, col = table.currentRow(), table.currentColumn()
            self.commitData.emit(editor)
            self.closeEditor.emit(editor, QStyledItemDelegate.EndEditHint.NoHint)
            QTimer.singleShot(0, lambda: table.move_down(row, col))
            return True
        return super().eventFilter(editor, event)

    def createEditor(self, parent, option, index):
        if index.column() == 5:
            editor = KeyPicker(parent, table_editor=True)
            persistent = QPersistentModelIndex(index)
            editor.advance.connect(lambda: self.finish_key(editor, persistent, True))
            editor.finished.connect(lambda: self.finish_key(editor, persistent, False))
            return editor
        if index.row() % 2 == 0 and self.parent().field_at(index.row(), index.column()) == "protocol":
            editor = QComboBox(parent)
            editor.addItems(["SSH", "RDP"])
            return editor
        return super().createEditor(parent, option, index)

    def finish_key(self, editor, index, advance=False):
        if editor.closed or not index.isValid():
            return
        editor.closed = True
        row, col = index.row(), index.column()
        self.commitData.emit(editor)
        self.closeEditor.emit(editor, QStyledItemDelegate.EndEditHint.NoHint)
        if advance:
            QTimer.singleShot(0, lambda: self.parent().move_down(row, col))

    def paint(self, painter, option, index):
        if not index.row() % 2 and index.column() == 0:
            painter.save()
            selected = bool(option.state & QApplication.style().StateFlag.State_Selected)
            painter.fillRect(option.rect, themes.color(self, "#493367" if selected else "#1d1b29"))
            painter.setPen(themes.color(self, "#eeecf7"))
            rect = option.rect.adjusted(5, 0, -25, 0)
            painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                             option.fontMetrics.elidedText(index.data() or "", Qt.TextElideMode.ElideRight, max(0, rect.width())))
            expanded = index.row() // 2 in self.parent().expanded_rows
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(themes.color(self, "#b68aff"))
            x, y = option.rect.right() - 12, option.rect.center().y()
            points = [(x - 4, y - 2), (x + 4, y - 2), (x, y + 3)] if expanded else [(x - 2, y - 4), (x - 2, y + 4), (x + 3, y)]
            painter.drawPolygon(QPolygon([QPoint(*point) for point in points]))
            painter.restore()
            return
        if index.column() == 5:
            selected = bool(option.state & QApplication.style().StateFlag.State_Selected) and (index.row() % 2 == self.parent().currentRow() % 2 or index.row() // 2 in self.parent().whole_rows)
            painter.save()
            issue = index.data(KEY_ISSUE_ROLE)
            gateway_issue = index.data(GATEWAY_KEY_ISSUE_ROLE) if not index.row() % 2 and index.row() // 2 not in self.parent().expanded_rows else ''
            # Keep red readable when the selection accent is bright (e.g. amber).
            error_selected = selected and bool(issue or gateway_issue)
            painter.fillRect(option.rect, themes.color(self, "#171621" if error_selected else "#493367" if selected else "#2b233a" if index.row() % 2 else "#1d1b29"))
            if error_selected:
                painter.setPen(themes.color(self, '#b68aff'))
                painter.drawRect(option.rect.adjusted(0, 0, -1, -1))
            painter.setFont(option.font)
            painter.setPen(themes.color(self, '#ff6b6b' if issue else "#cfb9ec" if index.data() else "#8f7da9"))
            text = str(index.data(KEY_LOCAL_PATH_ROLE) or index.data() or '') or ("Bastion 키" if index.row() % 2 else "키 선택")
            rect = option.rect.adjusted(5, 0, -26, 0)
            if gateway_issue:
                badge = 'Bastion 오류'
                width = option.fontMetrics.horizontalAdvance(badge) + 8
                badge_rect = QRect(rect.right() - width, rect.top(), width, rect.height())
                rect.setRight(badge_rect.left() - 4)
            painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                             option.fontMetrics.elidedText(text, Qt.TextElideMode.ElideMiddle, max(0, rect.width())))
            if gateway_issue:
                painter.setPen(themes.color(self, '#ff6b6b'))
                painter.drawText(badge_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, badge)
            self.parent().style().standardIcon(QStyle.StandardPixmap.SP_DirOpenIcon).paint(
                painter, QRect(option.rect.right() - 21, option.rect.center().y() - 8, 16, 16))
            painter.restore()
            return
        if index.row() % 2:
            text = index.data() or {1: "Bastion IP", 3: "사용자", 4: "22", 5: "Bastion 키"}.get(index.column(), "")
            selected = bool(option.state & QApplication.style().StateFlag.State_Selected) and (self.parent().currentRow() % 2 == 1 or index.row() // 2 in self.parent().whole_rows)
            painter.save()
            painter.fillRect(option.rect, themes.color(self, "#493367" if selected else "#2b233a"))
            painter.setFont(option.font)
            painter.setPen(themes.color(self, "#cfb9ec" if index.data() else "#8f7da9"))
            rect = option.rect.adjusted(5, 0, -5, 0)
            painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                             option.fontMetrics.elidedText(text, Qt.TextElideMode.ElideRight, max(0, rect.width())))
            painter.restore()
            return
        if self.parent().currentRow() % 2 == 1:
            option.state &= ~QApplication.style().StateFlag.State_Selected
        super().paint(painter, option, index)

    def editorEvent(self, event, model, option, index):
        if not index.row() % 2 and index.column() == 0 and event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton and event.position().x() >= option.rect.right() - 25:
            self.parent().toggle_bastion(index.row() // 2)
            return True
        if index.column() == 5 and event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton and event.position().x() >= option.rect.right() - 25:
            table = self.parent()
            table.commit_editor()
            table.setCurrentIndex(index)
            table.edit(index)
            QTimer.singleShot(0, lambda: self.browse_current_key(index))
            return True
        return super().editorEvent(event, model, option, index)

    def browse_current_key(self, index):
        table = self.parent()
        if table.currentIndex() == index:
            for editor in table.viewport().findChildren(KeyPicker):
                if editor.isVisible() and not editor.closed:
                    editor.browse()
                    break

    def setEditorData(self, editor, index):
        if isinstance(editor, KeyPicker):
            editor.setText(core.key_path_value(index.data() or ""))
        elif isinstance(editor, QComboBox):
            editor.setCurrentText(index.data() or "SSH")
        else:
            super().setEditorData(editor, index)

    def setModelData(self, editor, model, index):
        if isinstance(editor, KeyPicker):
            model.setData(index, core.key_path_value(editor.text()))
        elif isinstance(editor, QComboBox):
            model.setData(index, editor.currentText())
        else:
            super().setModelData(editor, model, index)


class ConnectionRowHeader(QHeaderView):
    def __init__(self, table):
        super().__init__(Qt.Orientation.Vertical, table)
        self.table = table
        self.anchor = None
        self.toggles = {}
        table.verticalScrollBar().valueChanged.connect(self.refresh_toggles)
        self.sectionResized.connect(self.refresh_toggles)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        image = QPixmap(24, 24)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setPen(QPen(themes.color(self, "#eee7ff"), 1))
        painter.setBrush(themes.color(self, "#282033"))
        painter.drawPolygon(QPolygon([QPoint(3, 8), QPoint(13, 8), QPoint(13, 3), QPoint(22, 12), QPoint(13, 21), QPoint(13, 16), QPoint(3, 16)]))
        painter.end()
        self.viewport().setCursor(QCursor(image, 21, 12))
        self.setToolTip("클릭/드래그: 연결 전체 선택\nCtrl+C: 숨긴 Bastion까지 복사")

    def refresh_toggles(self, *_):
        if not hasattr(self.table, 'is_paused') or self.table.mutating:
            return
        visible = set()
        for index, row in enumerate(self.table.rows()):
            y = self.sectionViewportPosition(index * 2)
            height = self.sectionSize(index * 2)
            if y + height <= 0 or y >= self.viewport().height():
                continue
            visible.add(index)
            if index not in self.toggles:
                toggle = QCheckBox(self.viewport())
                toggle.setCursor(Qt.CursorShape.PointingHandCursor)
                toggle.clicked.connect(lambda checked, r=index: self.table.activationRequested.emit(r, checked))
                self.toggles[index] = toggle
            toggle = self.toggles[index]
            active = not self.table.is_paused(row)
            toggle.setChecked(active)
            toggle.setText('활성' if active else '비활성')
            toggle.setAccessibleName(f'{index + 1}행 MobaXterm 활성 상태')
            toggle.setToolTip('끄면 Moba 저장 목록에서 제거 · 켜면 복원 후 세션 열기')
            toggle.setEnabled(bool(row.get('host', '').strip()) and self.table.can_toggle())
            toggle.setGeometry(34, y + 2, 86, max(26, height - 4))
            toggle.show()
        for index in set(self.toggles) - visible:
            toggle = self.toggles.pop(index)
            toggle.hide()
            toggle.setEnabled(False)
            toggle.deleteLater()

    def paintSection(self, painter, rect, index):
        painter.save()
        painter.fillRect(rect, themes.color(self, '#232132'))
        painter.setPen(themes.color(self, '#a7a2bd'))
        if index % 2 == 0:
            painter.drawText(rect.adjusted(4, 0, -88, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, str(index // 2 + 1))
        painter.setPen(themes.color(self, '#3b374e'))
        painter.drawLine(rect.bottomLeft(), rect.bottomRight())
        painter.restore()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.refresh_toggles()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_toggles()

    def mousePressEvent(self, event):
        section = self.logicalIndexAt(event.position().toPoint())
        if section >= 0 and event.button() == Qt.MouseButton.LeftButton:
            self.anchor = section // 2
            self.table.select_connection_rows(self.anchor, self.anchor, event.modifiers())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        section = self.logicalIndexAt(event.position().toPoint())
        if self.anchor is not None and section >= 0 and event.buttons() & Qt.MouseButton.LeftButton:
            self.table.select_connection_rows(self.anchor, section // 2)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self.anchor = None
        super().mouseReleaseEvent(event)


class ConnectionGrid(QTableWidget):
    bastionVisibilityChanged = Signal(bool)
    rowsEdited = Signal(object, object)
    activationRequested = Signal(int, bool)
    MAIN_FIELDS = ("name", "host", "protocol", *core.FIELDS[3:7])
    JUMP_FIELDS = (None, "bastion_host", None, "bastion_user", "bastion_port", "bastion_key_path", None)
    FULL_FIELDS = (*MAIN_FIELDS, *core.FIELDS[7:])

    def __init__(self, profile, protocol=lambda: "SSH", parent=None):
        super().__init__(0, len(self.MAIN_FIELDS), parent)
        self.profile = profile
        self.key_issue_cache = {}
        self.protocol = protocol
        self.history = []
        self.is_paused = lambda row: False
        self.can_toggle = lambda: False
        self.mutating = False
        self.drag_seed = None
        self.drag_target = None
        self.drag_before = None
        self.drag_series = False
        self.drag_position = None
        self.bastion_visible = False
        self.expanded_rows = set()
        self.whole_rows = set()
        self.row_mode = False
        self.row_anchor = None
        self.row_cursor = None
        self.drag_layer = 0
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.scroll_timer = QTimer(self)
        self.scroll_timer.setInterval(90)
        self.scroll_timer.timeout.connect(self.drag_autoscroll)
        self.setHorizontalHeaderLabels([dict(zip(core.FIELDS, core.HEADERS))[f] for f in self.MAIN_FIELDS])
        self.setAlternatingRowColors(False)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed |
                             QAbstractItemView.EditTrigger.AnyKeyPressed | QAbstractItemView.EditTrigger.SelectedClicked)
        self.setItemDelegate(ProtocolDelegate(self))
        for index, width in enumerate((160, 140, 58, 95, 52, 170, 130)):
            self.setColumnWidth(index, width)
        self.setVerticalHeader(ConnectionRowHeader(self))
        self.verticalHeader().setDefaultSectionSize(30)
        self.verticalHeader().setMinimumSectionSize(26)
        self.verticalHeader().setFixedWidth(122)
        self.horizontalHeader().setStretchLastSection(False)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.itemChanged.connect(self.on_item_changed)
        self.cellPressed.connect(self.leave_row_mode)
        self.append_rows(8, record=False)
        self.previous = self.rows()
        for keys, handler in (("Ctrl+V", self.paste), ("Ctrl+C", self.copy), ("Ctrl+D", self.fill_down),
                              ("Ctrl+Z", self.undo), ("Delete", self.clear_cells)):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(handler)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self.context_menu)
        self.set_details(False)
        toggle = QShortcut(QKeySequence('Alt+Return'), self)
        toggle.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        toggle.activated.connect(self.toggle_current_bastion)

    def leave_row_mode(self, *_):
        self.whole_rows.clear()
        self.row_mode = False
        self.row_anchor = self.row_cursor = None

    def refresh_key_states(self, *, force=False):
        if self.mutating:
            return
        if force:
            self.key_issue_cache.clear()
        previous = self.mutating
        self.mutating = True
        try:
            used = set()
            for row in range(self.rowCount()):
                item = self.item(row, 5)
                if item:
                    path = item.text()
                    used.add(path)
                    if path not in self.key_issue_cache:
                        self.key_issue_cache[path] = (core.key_path_value(path), core.key_path_issue(path), core.key_path_tooltip(path))
                    local, issue, tooltip = self.key_issue_cache[path]
                    item.setData(KEY_ISSUE_ROLE, issue)
                    item.setData(KEY_LOCAL_PATH_ROLE, local)
                    item.setData(GATEWAY_KEY_ISSUE_ROLE, '')
                    item.setToolTip((issue + '\n\n' if issue else '') + tooltip)
                    item.setData(Qt.ItemDataRole.AccessibleTextRole, local)
                    item.setData(Qt.ItemDataRole.AccessibleDescriptionRole, issue or tooltip)
                    item.setForeground(themes.color(self, '#ff6b6b' if issue else '#cfb9ec'))
            for index, row in enumerate(self.rows()):
                main, gateway = self.item(index * 2, 5), self.item(index * 2 + 1, 5)
                issue = gateway.data(KEY_ISSUE_ROLE) if row.get('bastion_host', '').strip() else ''
                if issue:
                    main.setData(GATEWAY_KEY_ISSUE_ROLE, issue)
                    main.setToolTip(main.toolTip() + '\n\nBastion 키 경로 확인 필요\n' + issue)
                    main.setData(Qt.ItemDataRole.AccessibleDescriptionRole, str(main.data(KEY_ISSUE_ROLE) or '') + '\nBastion 키 경로 확인 필요\n' + issue)
            self.key_issue_cache = {path: self.key_issue_cache[path] for path in used}
            self.viewport().update()
        finally:
            self.mutating = previous

    def toggle_current_bastion(self):
        row = max(0, self.currentRow()) // 2
        self.toggle_bastion(row)
        self.leave_row_mode()
        self.setCurrentCell(row * 2 + (1 if row in self.expanded_rows else 0), 1)
        self.setFocus()

    def set_details(self, enabled):
        for col in (5, 6):
            self.setColumnHidden(col, not enabled)

    def set_bastion(self, enabled):
        self.commit_editor()
        self.bastion_visible = enabled
        self.expanded_rows = set(range(self.logical_count())) if enabled else set()
        for row in range(1, self.rowCount(), 2):
            self.setRowHidden(row, not enabled)
        if not enabled and self.currentRow() % 2:
            self.setCurrentCell(self.currentRow() - 1, max(0, self.currentColumn()))
        self.bastionVisibilityChanged.emit(bool(enabled))
        self.viewport().update()

    def toggle_bastion(self, row):
        self.commit_editor()
        if row in self.expanded_rows:
            self.expanded_rows.remove(row)
        else:
            self.expanded_rows.add(row)
        self.setRowHidden(row * 2 + 1, row not in self.expanded_rows)
        self.bastion_visible = len(self.expanded_rows) == self.logical_count()
        self.bastionVisibilityChanged.emit(self.bastion_visible)
        self.viewport().update()

    def select_connection_rows(self, first, last, modifiers=Qt.KeyboardModifier.NoModifier):
        self.commit_editor()
        if modifiers & Qt.KeyboardModifier.ShiftModifier and self.row_anchor is not None:
            first = self.row_anchor
        picked = set(range(min(first, last), max(first, last) + 1))
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            picked ^= self.whole_rows
        self.setCurrentCell(last * 2, 0)
        self.clearSelection()
        for row in sorted(picked):
            self.setRangeSelected(QTableWidgetSelectionRange(row * 2, 0, row * 2 + 1, self.columnCount() - 1), True)
        self.whole_rows = picked
        self.row_mode = True
        self.row_anchor, self.row_cursor = first, last
        self.setFocus()

    def field_at(self, row, column):
        return (self.JUMP_FIELDS if row % 2 else self.MAIN_FIELDS)[column]

    def logical_count(self):
        return self.rowCount() // 2

    def rows(self):
        result = []
        for row in range(0, self.rowCount(), 2):
            record = {}
            for physical, fields in ((row, self.MAIN_FIELDS), (row + 1, self.JUMP_FIELDS)):
                for col, field in enumerate(fields):
                    if field:
                        item = self.item(physical, col)
                        record[field] = item.text() if item else ""
            result.append(record)
        return result

    def remember(self):
        self.history.append(copy.deepcopy(self.previous))
        self.history = self.history[-50:]

    def set_rows(self, rows):
        if self.bastion_visible:
            self.expanded_rows = set(range(len(rows)))
        self.expanded_rows.intersection_update(range(len(rows)))
        self.leave_row_mode()
        self.mutating = True
        self.setRowCount(len(rows) * 2)
        for r, row in enumerate(rows):
            for layer, fields in enumerate((self.MAIN_FIELDS, self.JUMP_FIELDS)):
                physical = r * 2 + layer
                self.setVerticalHeaderItem(physical, QTableWidgetItem("" if layer else str(r + 1)))
                self.setRowHeight(physical, 28 if layer else 32)
                for c, field in enumerate(fields):
                    value = str(row.get(field, ""))
                    if field in ("name", "host", "bastion_host"):
                        value = value.strip()
                    item = QTableWidgetItem(value if field else ("Bastion" if c == 0 else ""))
                    if layer:
                        item.setBackground(themes.color(self, "#2b233a"))
                        item.setForeground(themes.color(self, "#cfb9ec") if field else themes.color(self, "#9780b6"))
                    if not field:
                        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                    self.setItem(physical, c, item)
                self.setRowHidden(physical, bool(layer and r not in self.expanded_rows))
        self.mutating = False
        self.previous = self.rows()
        self.bastionVisibilityChanged.emit(bool(rows) and len(self.expanded_rows) == len(rows))
        self.refresh_states()

    def refresh_states(self):
        previous = self.mutating
        self.mutating = True
        try:
            for index, row in enumerate(self.rows()):
                paused = self.is_paused(row)
                header = self.verticalHeaderItem(index * 2)
                header.setText(f'{index + 1} 보관' if paused else str(index + 1))
                header.setToolTip('비활성: 이 PC의 MobaXterm 목록에서 제외됩니다.' if paused else 'MobaXterm 반영 대상')
                header.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                for layer in (0, 1):
                    for col in range(self.columnCount()):
                        item = self.item(index * 2 + layer, col)
                        font = item.font()
                        if font.italic() != paused:
                            font.setItalic(paused)
                            item.setFont(font)
        finally:
            self.mutating = previous
        self.verticalHeader().refresh_toggles()
        self.refresh_key_states()

    def append_rows(self, count=1, *, record=True):
        if self.logical_count() + count > 2000:
            raise ValueError("일괄 입력은 최대 2,000행까지 가능합니다.")
        if record and hasattr(self, "previous"):
            self.remember()
        rows = self.rows() + [core.new_row(self.profile(), self.protocol()) for _ in range(count)]
        self.set_rows(rows)

    def on_item_changed(self, item):
        if self.mutating:
            return
        self.remember()
        if self.field_at(item.row(), item.column()) in ("name", "host", "bastion_host"):
            self.mutating = True
            item.setText(item.text().strip())
            self.mutating = False
        if item.row() % 2 == 0 and self.field_at(item.row(), item.column()) == "protocol" and item.text().upper() in core.DEFAULTS:
            rows = self.rows()
            old = rows[item.row() // 2]
            fresh = core.new_row(self.profile(), item.text().upper())
            for f in ("host", "name", "folder"):
                fresh[f] = old[f]
            rows[item.row() // 2] = fresh
            self.set_rows(rows)
        self.rowsEdited.emit(self.previous, self.rows())
        self.previous = self.rows()
        self.refresh_states()

    def paste_text(self, text):
        matrix = core.parse_clipboard(text)
        if not matrix:
            return
        physical, c0 = max(0, self.currentRow()), max(0, self.currentColumn())
        r0, layer = divmod(physical, 2)
        fields = self.JUMP_FIELDS if layer else self.MAIN_FIELDS
        if not layer and c0 == 0 and all(len(r) == 1 and re.fullmatch(r'[0-9a-fA-F:.]+', r[0].strip()) for r in matrix):
            c0 = 1
        if not layer and c0 == 0 and all(len(r) == len(self.FULL_FIELDS) for r in matrix):
            fields = self.FULL_FIELDS
        if r0 + len(matrix) > 2000 or c0 + max(map(len, matrix), default=0) > len(fields):
            raise ValueError("붙여넣을 범위가 표의 최대 크기를 넘습니다.")
        self.remember()
        rows = self.rows()
        while len(rows) < r0 + len(matrix):
            rows.append(core.new_row(self.profile(), self.protocol()))
        for dy, values in enumerate(matrix):
            for dx, value in enumerate(values):
                field = fields[c0 + dx]
                if field:
                    rows[r0 + dy][field] = value.strip()
            if not layer and c0 <= 2 < c0 + len(values):
                kind = rows[r0 + dy]["protocol"].upper()
                if kind in core.DEFAULTS:
                    old = self.previous[r0 + dy] if r0 + dy < len(self.previous) else core.new_row(self.profile(), self.protocol())
                    for field in ("user", "port", "key_path", "bastion_host", "bastion_user", "bastion_port", "bastion_key_path"):
                        pasted_fields = set(fields[c0:c0 + len(values)])
                        if field not in pasted_fields and rows[r0 + dy][field] == old[field]:
                            rows[r0 + dy][field] = self.profile()[kind][field]
                    rows[r0 + dy]["protocol"] = kind
        self.set_rows(rows)
        self.setCurrentCell(physical, c0)

    def paste(self):
        try:
            self.paste_text(QApplication.clipboard().text())
        except ValueError as exc:
            QMessageBox.warning(self, "붙여넣기", str(exc))

    def copy(self):
        self.commit_editor()
        rows = [{**r, **{f: core.key_path_value(r.get(f, '')) for f in portable.KEY_FIELDS}} for r in self.rows()]
        if self.whole_rows:
            import io
            output = io.StringIO()
            writer = csv.writer(output, delimiter="\t", lineterminator="\r\n")
            writer.writerows([[rows[r].get(f, "") for f in self.FULL_FIELDS] for r in sorted(self.whole_rows)])
            QApplication.clipboard().setText(output.getvalue().rstrip("\r\n"))
            return
        selected = self.selectedRanges()
        if not selected:
            return
        area = self.selection_rectangle()
        layer = max(0, self.currentRow()) % 2
        fields = self.JUMP_FIELDS if layer else self.MAIN_FIELDS
        text = "\r\n".join("\t".join(rows[r].get(fields[c], "") for c in range(area[1], area[3] + 1))
                           for r in range(area[0], area[2] + 1))
        QApplication.clipboard().setText(text)

    def fill_down(self):
        selected = self.selectedRanges()
        if not selected:
            return
        area = self.selection_rectangle()
        fields = self.JUMP_FIELDS if max(0, self.currentRow()) % 2 else self.MAIN_FIELDS
        rows = self.rows()
        if area[0] == area[2]:
            self.duplicate_rows()
            return
        self.remember()
        for r in range(area[0] + 1, area[2] + 1):
            for c in range(area[1], area[3] + 1):
                if fields[c]:
                    rows[r][fields[c]] = rows[area[0]][fields[c]]
        self.set_rows(rows)

    def duplicate_rows(self):
        chosen = sorted({i.row() // 2 for i in self.selectedIndexes()}) or [max(0, self.currentRow()) // 2]
        rows = self.rows()
        if len(rows) + len(chosen) > 2000:
            raise ValueError("일괄 입력은 최대 2,000행까지 가능합니다.")
        self.remember()
        for r in reversed(chosen):
            new = copy.deepcopy(rows[r])
            new["name"] = ""
            rows.insert(r + 1, new)
        expanded = set()
        for r in self.expanded_rows:
            moved = r + sum(i < r for i in chosen)
            expanded.add(moved)
            if r in chosen:
                expanded.add(moved + 1)
        self.expanded_rows = expanded
        self.set_rows(rows)
        self.setCurrentCell((chosen[0] + 1) * 2, 0)

    def delete_rows(self):
        chosen = {i.row() // 2 for i in self.selectedIndexes()}
        self.remember()
        self.expanded_rows = {r - sum(i < r for i in chosen) for r in self.expanded_rows if r not in chosen}
        self.set_rows([row for r, row in enumerate(self.rows()) if r not in chosen] or [core.new_row(self.profile(), self.protocol())])

    def commit_editor(self):
        editor = QApplication.focusWidget()
        candidate = editor
        while candidate is not None and candidate != self:
            if isinstance(candidate, KeyPicker):
                delegate = self.itemDelegateForIndex(self.currentIndex())
                delegate.finish_key(candidate, self.currentIndex())
                return
            candidate = candidate.parentWidget()
        if self.state() == QAbstractItemView.State.EditingState and isinstance(editor, (QLineEdit, QComboBox)):
            delegate = self.itemDelegateForIndex(self.currentIndex())
            delegate.commitData.emit(editor)
            delegate.closeEditor.emit(editor, QStyledItemDelegate.EndEditHint.NoHint)

    def move_down(self, row=None, column=None):
        self.leave_row_mode()
        row = self.currentRow() if row is None else row
        column = self.currentColumn() if column is None else column
        if row < 0:
            row, column = -1, 0
        next_row = row + 2 if row >= 0 else 0
        if next_row // 2 >= 2000:
            return
        if next_row >= self.rowCount():
            self.append_rows()
        self.setCurrentCell(next_row, max(0, column))
        self.scrollToItem(self.item(next_row, max(0, column)))
        self.setFocus()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and event.modifiers() == Qt.KeyboardModifier.AltModifier:
            self.toggle_current_bastion()
            event.accept()
            return
        if self.row_mode:
            if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                row = min(self.logical_count() - 1, max(0, self.row_cursor + (-1 if event.key() == Qt.Key.Key_Up else 1)))
                first = self.row_anchor if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else row
                self.select_connection_rows(first, row)
                self.scrollToItem(self.item(row * 2, 0))
                event.accept()
                return
            if event.key() == Qt.Key.Key_Right:
                row = self.row_cursor
                self.leave_row_mode()
                self.clearSelection()
                self.setCurrentCell(row * 2, 0)
                event.accept()
                return
            if event.key() == Qt.Key.Key_Left:
                event.accept()
                return
        elif event.key() == Qt.Key.Key_Left and self.currentColumn() == 0:
            row = max(0, self.currentRow()) // 2
            self.select_connection_rows(row, row)
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and self.drag_seed:
            self.cancel_fill()
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.modifiers():
            self.commit_editor()
            self.move_down()
            event.accept()
            return
        super().keyPressEvent(event)

    def selection_rectangle(self):
        ranges = self.selectedRanges()
        if not ranges:
            return None
        area = next((r for r in ranges if r.topRow() <= self.currentRow() <= r.bottomRow()
                     and r.leftColumn() <= self.currentColumn() <= r.rightColumn()), ranges[-1])
        return (area.topRow() // 2, area.leftColumn(), area.bottomRow() // 2, area.rightColumn())

    def rectangle_pixels(self, rectangle):
        if rectangle is None:
            return QRect()
        top, left, bottom, right = rectangle
        visible = [c for c in range(left, right + 1) if not self.isColumnHidden(c)]
        if not visible or bottom >= self.logical_count():
            return QRect()
        layer = self.drag_layer if self.drag_seed else max(0, self.currentRow()) % 2
        first = self.visualRect(self.model().index(top * 2 + layer, visible[0]))
        last = self.visualRect(self.model().index(bottom * 2 + layer, visible[-1]))
        return first.united(last)

    def fill_handle(self):
        rect = self.rectangle_pixels(self.selection_rectangle())
        if rect.isEmpty():
            return QRect()
        return QRect(rect.right() - 5, rect.bottom() - 5, 9, 9)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self.viewport())
        if self.drag_target:
            area = self.rectangle_pixels(self.drag_target)
            painter.setPen(QPen(themes.color(self, "#ba91ff"), 2))
            fill_color = themes.color(self, '#a475fb')
            fill_color.setAlpha(24)
            painter.setBrush(fill_color)
            painter.drawRect(area.adjusted(0, 0, -1, -1))
        handle = self.fill_handle()
        if not handle.isEmpty():
            painter.setBrush(themes.color(self, "#b68aff"))
            painter.setPen(QPen(themes.color(self, "#171220"), 1))
            painter.drawRect(handle)
        painter.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.fill_handle().adjusted(-3, -3, 3, 3).contains(event.position().toPoint()):
            self.commit_editor()
            self.drag_seed = self.selection_rectangle()
            self.drag_layer = max(0, self.currentRow()) % 2
            self.drag_target = self.drag_seed
            self.drag_before = copy.deepcopy(self.rows())
            self.drag_series = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            self.drag_position = event.position().toPoint()
            self.scroll_timer.start()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.drag_seed:
            self.drag_position = event.position().toPoint()
            self.drag_series = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            self.preview_fill(self.drag_position)
            event.accept()
            return
        if self.fill_handle().adjusted(-3, -3, 3, 3).contains(event.position().toPoint()):
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)
            self.viewport().setToolTip("드래그: 복사   Ctrl+드래그: 번호 +1")
        else:
            self.viewport().unsetCursor()
            self.viewport().setToolTip("")
        super().mouseMoveEvent(event)

    def preview_fill(self, point):
        top, left, bottom, right = self.drag_seed
        y = max(0, min(point.y(), self.viewport().height() - 1))
        x = max(0, min(point.x(), self.viewport().width() - 1))
        physical = self.rowAt(y)
        row = physical // 2
        if physical < 0:
            last = self.rowCount() - 1
            row = self.logical_count() + max(0, (y - self.rowViewportPosition(last) - self.rowHeight(last)) // 60)
        row = min(1999, row)
        col = self.columnAt(x)
        if col < 0:
            col = max(c for c in range(self.columnCount()) if not self.isColumnHidden(c))
        vertical = max(top - row, row - bottom, 0)
        horizontal = max(left - col, col - right, 0)
        if vertical >= horizontal:
            target = (min(top, row), left, max(bottom, row), right)
        else:
            target = (top, min(left, col), bottom, max(right, col))
        if target[2] >= self.logical_count():
            self.append_rows(target[2] - self.logical_count() + 1, record=False)
        self.drag_target = target
        self.viewport().update()

    def drag_autoscroll(self):
        if not self.drag_seed or self.drag_position is None:
            self.scroll_timer.stop()
            return
        point = self.drag_position
        bar = self.verticalScrollBar()
        if point.y() > self.viewport().height() - 20:
            if bar.value() == bar.maximum() and self.logical_count() < 2000:
                self.append_rows(min(4, 2000 - self.logical_count()), record=False)
            bar.setValue(bar.value() + max(1, bar.singleStep()))
        elif point.y() < 20:
            bar.setValue(bar.value() - max(1, bar.singleStep()))
        hbar = self.horizontalScrollBar()
        if point.x() > self.viewport().width() - 20:
            hbar.setValue(hbar.value() + max(1, hbar.singleStep()))
        elif point.x() < 20:
            hbar.setValue(hbar.value() - max(1, hbar.singleStep()))
        self.preview_fill(point)

    def apply_fill(self, seed, target, *, series=False, before=None):
        before = copy.deepcopy(self.rows()) if before is None else before
        rows = self.rows()
        for r in range(seed[0], seed[2] + 1):
            rows[r] = copy.deepcopy(before[r])
        layer = self.drag_layer
        fields = self.JUMP_FIELDS if layer else self.MAIN_FIELDS
        # Reserved cells in the Bastion row are display-only. Fill a temporary
        # matrix and copy back editable fields, preserving the connection above.
        whole = bool(self.whole_rows and seed[1] == 0 and seed[3] == self.columnCount() - 1)
        fill_fields = self.FULL_FIELDS if whole else tuple(field or f"_reserved_{col}" for col, field in enumerate(fields))
        matrix = [{**row, **{field: "" for field in fill_fields if field.startswith("_reserved_")}} for row in rows]
        fill_seed = (seed[0], 0, seed[2], len(fill_fields) - 1) if whole else seed
        fill_target = (target[0], 0, target[2], len(fill_fields) - 1) if whole else target
        result = spreadsheet_fill.fill(matrix, fill_fields, fill_seed, fill_target, series=series)
        result = [{field: row[field] for field in core.FIELDS} for row in result]
        self.history.append(copy.deepcopy(before))
        self.history = self.history[-50:]
        self.set_rows(result)
        self.setCurrentCell(target[0] * 2 + layer, target[1])
        self.clearSelection()
        self.setRangeSelected(QTableWidgetSelectionRange(target[0] * 2 + layer, target[1], target[2] * 2 + layer, target[3]), True)
        if whole:
            self.whole_rows = set(range(target[0], target[2] + 1))
        self.viewport().update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.drag_seed:
            seed, target, before = self.drag_seed, self.drag_target, self.drag_before
            series = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            self.scroll_timer.stop()
            self.drag_seed = self.drag_target = self.drag_before = None
            self.drag_position = None
            if target != seed:
                try:
                    self.apply_fill(seed, target, series=series, before=before)
                except ValueError as exc:
                    self.set_rows(before)
                    QMessageBox.warning(self, "채우기", str(exc))
            else:
                self.set_rows(before)
            self.viewport().unsetCursor()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def cancel_fill(self):
        before = self.drag_before
        self.scroll_timer.stop()
        self.drag_seed = self.drag_target = self.drag_before = None
        self.drag_position = None
        if before is not None:
            self.set_rows(before)
        self.viewport().unsetCursor()
        self.viewport().update()

    def clear_cells(self):
        self.remember()
        rows = self.rows()
        for index in self.selectedIndexes():
            field = self.field_at(index.row(), index.column())
            if field and index.row() % 2 == max(0, self.currentRow()) % 2:
                rows[index.row() // 2][field] = ""
        self.set_rows(rows)

    def undo(self):
        if self.history:
            self.set_rows(self.history.pop())

    def context_menu(self, point):
        menu = QMenu(self)
        for title, action in (("붙여넣기   Ctrl+V", self.paste), ("복사   Ctrl+C", self.copy),
                              ("아래로 채우기   Ctrl+D", self.fill_down), ("행 복제", self.duplicate_rows),
                              ("행 삭제", self.delete_rows), ("실행 취소   Ctrl+Z", self.undo)):
            menu.addAction(title, action)
        menu.exec(self.viewport().mapToGlobal(point))


class RegistrationWorker(QObject):
    progress = Signal(str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, target, rows, root, managed=None, operation=None, allow_missing_keys=(), decisions=None, disabled=()):
        super().__init__()
        self.target, self.rows, self.root = target, rows, root
        self.managed = managed
        self.operation = operation
        self.allow_missing_keys = allow_missing_keys
        self.decisions = decisions or {}
        self.disabled = disabled

    def run(self):
        try:
            options = {}
            if self.allow_missing_keys:
                options['allow_missing_keys'] = self.allow_missing_keys
            if self.decisions:
                options['decisions'] = self.decisions
            if self.disabled:
                options['disabled'] = self.disabled
            if self.operation:
                options['resume' if self.operation['enable'] else 'pause'] = self.operation['selected']
            result = integration.register(self.target, self.rows, self.root, self.progress.emit, managed=self.managed, **options)
            if self.operation and self.operation['enable']:
                result['open_requested'] = 0
                try:
                    for row in self.operation['selected']:
                        if session_state.identity(row) in result.get('skipped', []):
                            continue
                        integration.open_session(self.target, row, **({'allow_missing_keys': self.allow_missing_keys} if self.allow_missing_keys else {}))
                        result['open_requested'] += 1
                except (OSError, ValueError) as exc:
                    result['open_error'] = str(exc)
            self.finished.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc) + ('\n반영 전에 다시 변경되었습니다. MobaXterm 반영을 눌러 사용할 정보를 다시 선택하세요.'
                                        if isinstance(exc, integration.BookmarkConflict) else ''))


class MobaImportDialog(QDialog):
    def __init__(self, parent, path=None, message=''):
        super().__init__(parent)
        self.snapshot = None
        self.setWindowTitle('MobaXterm에서 가져오기')
        self.resize(780, 500)
        layout = QVBoxLayout(self)
        source = QHBoxLayout()
        self.source = QLineEdit()
        self.source.setReadOnly(True)
        self.source.setPlaceholderText('MobaXterm.ini 또는 .mxtsessions 파일 선택')
        self.source.setAccessibleName('Moba 가져오기 원본 파일')
        source.addWidget(self.source, 1)
        source.addWidget(button('파일 선택', self.browse))
        layout.addLayout(source)
        self.summary = label(message, 'muted')
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.preview = QTableWidget(0, 7)
        self.preview.setHorizontalHeaderLabels(['연결 이름', 'IP', '방식', '사용자', '포트', '키 파일명', '폴더'])
        self.preview.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.preview.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.preview.horizontalHeader().setStretchLastSection(True)
        for i, width in enumerate((140, 130, 55, 90, 55, 140, 100)):
            self.preview.setColumnWidth(i, width)
        layout.addWidget(self.preview, 1)
        modes = QHBoxLayout()
        modes.addWidget(label('가져오기 방식'))
        self.mode = QComboBox()
        self.mode.addItem('없는 것만 가져오기', 'missing')
        self.mode.addItem('현재 목록 덮어쓰기', 'replace')
        modes.addWidget(self.mode, 1)
        layout.addLayout(modes)
        layout.addWidget(label('중복 확인: 같은 IP + 같은 키 파일명. MobaXterm 원본은 유지됩니다.', 'muted'))
        actions = QHBoxLayout()
        actions.addStretch(1)
        actions.addWidget(button('취소', self.reject))
        self.confirm = button('가져오기', self.accept, 'primary')
        self.confirm.setEnabled(False)
        actions.addWidget(self.confirm)
        layout.addLayout(actions)
        if path:
            self.load(path)

    def load(self, path):
        self.snapshot = None
        self.confirm.setEnabled(False)
        self.preview.setRowCount(0)
        self.source.setText(str(path))
        try:
            candidate = moba_import.read_snapshot(path)
        except (ValueError, OSError) as exc:
            self.summary.setText(str(exc))
            return
        self.snapshot = candidate
        self.summary.setText(f'SSH/RDP {len(candidate.rows)}개 · 원본 파일 {len(candidate.sources)}개' +
                             (f' · 다른 방식 {candidate.skipped}개 제외' if candidate.skipped else ''))
        self.preview.setRowCount(len(candidate.rows))
        for i, row in enumerate(candidate.rows):
            values = [row[f] for f in ('name', 'host', 'protocol', 'user', 'port')]
            values += [moba_import.key_filename(row) or '없음', row['folder']]
            for j, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(row['key_path'] if j == 5 else value)
                self.preview.setItem(i, j, item)
        self.confirm.setEnabled(True)

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Moba 세션 파일 선택', '',
                                             'Moba 세션 (*.ini *.mxtsessions);;모든 파일 (*)')
        if path:
            self.load(path)


class MobaConflictDialog(QDialog):
    def __init__(self, incoming, matches, parent=None):
        super().__init__(parent)
        self.decision = ('cancel', None)
        self.setWindowTitle('겹치는 연결 확인')
        self.resize(760, 510)
        layout = QVBoxLayout(self)
        endpoint = any(moba_import.same_endpoint(incoming, row) for _, row in matches)
        layout.addWidget(label('같은 IP와 키 파일명이 있습니다.' if endpoint else '같은 폴더에 같은 연결 이름이 있습니다.'))
        self.existing = QComboBox()
        self.existing.setAccessibleName('비교할 기존 연결')
        for index, row in matches:
            self.existing.addItem(f"{row['folder']} / {row['name']} · {row['protocol']}:{row['port']}", index)
        layout.addWidget(self.existing)
        table = QTableWidget(len(core.FIELDS), 3)
        table.setHorizontalHeaderLabels(['항목', '기존 연결', 'Moba에서 가져온 연결'])
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setColumnWidth(0, 115)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        def refresh():
            old = dict(matches)[self.existing.currentData()]
            for i, f in enumerate(core.FIELDS):
                for j, value in enumerate((core.HEADERS[i], old[f] or '없음', incoming[f] or '없음')):
                    item = QTableWidgetItem(value)
                    item.setToolTip(value)
                    if j and old[f] != incoming[f]:
                        item.setBackground(themes.color(self, '#493367'))
                    table.setItem(i, j, item)
        self.existing.currentIndexChanged.connect(refresh)
        refresh()
        layout.addWidget(table, 1)
        layout.addWidget(label('둘 다 유지하면 같은 이름에만 (Moba 2)처럼 번호를 붙입니다.', 'muted'))
        actions = QHBoxLayout()
        def choose(action):
            self.decision = action, self.existing.currentData()
            self.accept()
        for title, action in (('기존 유지', 'keep'), ('Moba 정보 사용', 'replace'), ('둘 다 유지', 'both')):
            actions.addWidget(button(title, lambda checked=False, a=action: choose(a)))
        actions.addStretch(1)
        actions.addWidget(button('전체 취소', self.reject))
        layout.addLayout(actions)


class MainWindow(QMainWindow):
    def __init__(self, store, *, dry_run=False, no_tray=False):
        super().__init__()
        self.store, self.dry_run, self.no_tray = store, dry_run, no_tray
        self.quitting = False
        self.hotkey = None
        self.registration_thread = None
        self.registration_operation = None
        self.update_dialog = None
        self.moba_reviewing = False
        self.workspace = None
        self.shared_error = ''
        self.shared_error_snapshot = None
        core.configure_key_paths(store.state)
        try:
            self.workspace = shared_file.Workspace(store)
        except (OSError, ValueError) as exc:
            self.shared_error = str(exc)
        core.configure_key_paths(store.state, self.workspace.path if self.workspace else None)
        self.setWindowTitle("Moba Quick Connect " + core.VERSION)
        self.setWindowIcon(icon())
        self.resize(860, 520)
        self.setMinimumSize(760, 420)
        central = QWidget()
        self.setCentralWidget(central)
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        right = QWidget()
        right.setObjectName("page")
        body = QVBoxLayout(right)
        body.setContentsMargins(12, 10, 12, 8)
        body.setSpacing(8)
        header = QHBoxLayout()
        header.addWidget(button("연결 입력", lambda: self.select_page(0), "quiet"))
        header.addStretch(1)
        self.profiles = QComboBox()
        self.profiles.setAccessibleName("기본값 프로필")
        self.profiles.setMinimumWidth(110)
        self.profiles.setMaximumWidth(180)
        header.addWidget(self.profiles)
        header.addWidget(button("+", self.new_profile, "quiet"))
        self.theme_picker = QComboBox()
        self.theme_picker.setAccessibleName("테마 색상")
        self.theme_picker.setMaximumWidth(100)
        for identity, title, _ in themes.PRESETS:
            self.theme_picker.addItem(title, identity)
        current_theme = self.theme_picker.findData(self.store.state['theme'])
        self.theme_picker.setCurrentIndex(max(0, current_theme))
        self.theme_picker.currentIndexChanged.connect(self.change_theme)
        header.addWidget(self.theme_picker)
        header.addWidget(button("색상", self.pick_theme_color, "quiet"))
        files = button("파일", name="quiet")
        menu = QMenu(files)
        menu.addAction("공유 파일 열기", self.open_shared)
        menu.addAction("새 공유 파일", self.create_shared)
        menu.addAction("공유 파일 저장", lambda: self.save_shared(manual=True))
        menu.addAction("공유 파일 연결 해제", self.unlink_shared)
        menu.addSeparator()
        menu.addAction('MobaXterm에서 가져오기', self.import_moba)
        menu.addAction("연결 가져오기", self.import_package)
        menu.addAction("입력한 연결 내보내기 (키 포함)", self.export_current_package)
        menu.addAction("등록 기록 내보내기 (키 포함)", lambda: self.perform(lambda: self.export_package_rows(self.store.state["connections"])))
        menu.addAction("MobaXterm 세션 파일만 내보내기", self.export_bulk)
        menu.addSeparator()
        menu.addAction('새 버전 확인', self.show_updates)
        files.setMenu(menu)
        header.addWidget(files)
        header.addWidget(button("기본값 설정", lambda: self.select_page(1), "quiet"))
        self.update_button = button('업데이트', self.show_updates, 'quiet')
        self.update_button.setToolTip('현재 ' + core.VERSION + ' · 새 버전 확인 및 다운로드')
        header.addWidget(self.update_button)
        header.addWidget(button("숨기기", self.hide, "quiet"))
        body.addLayout(header)
        self.pages = QStackedWidget()
        body.addWidget(self.pages, 1)
        self.make_bulk()
        self.make_settings()
        self.status = label("", "status")
        self.status.setWordWrap(True)
        self.status.hide()
        self.status.setToolTip("Moba Quick Connect " + core.VERSION + " · Ctrl+Shift+Space")
        body.addWidget(self.status)
        layout.addWidget(right, 1)
        self.profiles.currentTextChanged.connect(self.change_profile)
        self.refresh_profiles()
        self.select_page(0)
        self.apply_theme()
        if self.workspace and self.workspace.path:
            self.grid.set_rows(self.workspace.draft or [core.new_row(self.store.profile)])
            self.shared_keys.setChecked(self.workspace.include_keys)
        elif isinstance(self.store.state.get('update_resume_rows'), list):
            restored = self.store.state.pop('update_resume_rows')
            self.grid.set_rows(restored)
            try:
                self.store.save()
            except OSError:
                self.store.state['update_resume_rows'] = restored
        self.refresh_shared_status(self.shared_error)
        self.shared_timer = QTimer(self)
        self.shared_timer.setInterval(2500)
        self.shared_timer.timeout.connect(self.poll_shared)
        self.shared_timer.start()
        self.key_status_timer = QTimer(self)
        self.key_status_timer.setInterval(2500)
        self.key_status_timer.timeout.connect(self.refresh_key_status)
        self.key_status_timer.start()
        QShortcut(QKeySequence('Ctrl+S'), self).activated.connect(lambda: self.save_shared(manual=True))
        if not self.store.state["moba_exe"]:
            self.store.state["moba_exe"] = discover_moba()
        self.exe_field.setText(self.store.state["moba_exe"])
        self.tray = None
        if not no_tray and QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(icon(), self)
            self.tray.setToolTip("Moba Quick Connect · Ctrl+Shift+Space")
            menu = QMenu()
            menu.addAction("빠른 연결", self.show_popup)
            menu.addAction("기본값 설정", lambda: (self.show_popup(), self.select_page(1)))
            menu.addAction('새 버전 확인', self.show_updates)
            menu.addSeparator()
            menu.addAction("종료", self.quit_app)
            self.tray.setContextMenu(menu)
            self.tray.activated.connect(lambda reason: self.show_popup() if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
            self.tray.show()
        for sequence, callback in (("Escape", self.escape), ("Ctrl+Return", self.primary_action),
                                    ("Ctrl+1", lambda: self.select_page(0)), ("Ctrl+2", lambda: self.select_page(1))):
            QShortcut(QKeySequence(sequence), self).activated.connect(callback)


    def make_bulk(self):
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        shared = QHBoxLayout()
        shared.addWidget(button("공유 파일 열기", self.open_shared))
        shared.addWidget(button("새 파일", self.create_shared))
        self.shared_label = label("공유 파일을 선택하세요.", "muted")
        self.shared_label.setMinimumWidth(90)
        self.shared_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        shared.addWidget(self.shared_label, 1)
        self.shared_keys = QCheckBox("키 포함")
        self.shared_keys.setToolTip("공유 ZIP에 키 파일을 포함합니다. ZIP은 암호화되지 않습니다.")
        self.shared_keys.clicked.connect(self.change_shared_keys)
        shared.addWidget(self.shared_keys)
        self.shared_save = button("저장", lambda: self.save_shared(manual=True))
        shared.addWidget(self.shared_save)
        outer.addLayout(shared)
        controls = QHBoxLayout()
        controls.addWidget(button("+ 행 추가", lambda: self.grid.append_rows()))
        controls.addWidget(button("행 복제", lambda: self.grid.duplicate_rows()))
        controls.addWidget(button("행 삭제", lambda: self.grid.delete_rows()))
        controls.addStretch(1)
        self.bulk_protocol = QComboBox()
        self.bulk_protocol.addItems(["SSH", "RDP"])
        self.bulk_protocol.setAccessibleName("일괄 새 행 기본 방식")
        self.bulk_protocol.setToolTip("빈 행과 새 행에 적용할 기본 방식")
        self.bulk_protocol.currentTextChanged.connect(self.change_bulk_kind)
        controls.addWidget(self.bulk_protocol)
        self.details = QCheckBox("키 / 폴더")
        self.details.setChecked(True)
        self.details.toggled.connect(lambda checked: self.grid.set_details(checked))
        controls.addWidget(self.details)
        self.bastion_rows = button("Bastion 모두 펼치기")
        self.bastion_rows.setCheckable(True)
        self.bastion_rows.setToolTip("Alt+Enter: 현재 연결의 Bastion 펼치기/접기")
        self.bastion_rows.toggled.connect(lambda checked: self.grid.set_bastion(checked))
        controls.addWidget(self.bastion_rows)
        outer.addLayout(controls)
        self.grid = ConnectionGrid(lambda: self.store.profile, lambda: self.bulk_protocol.currentText())
        self.grid.is_paused = self.row_paused
        self.grid.can_toggle = lambda: bool(self.workspace and self.workspace.path) and self.registration_thread is None
        self.grid.activationRequested.connect(lambda index, enabled: self.change_sessions(enable=enabled, indices=[index]))
        self.grid.rowsEdited.connect(self.migrate_paused_name)
        self.grid.bastionVisibilityChanged.connect(self.sync_bastion_button)
        self.grid.set_details(self.details.isChecked())
        self.grid.setAccessibleName("일괄 연결 입력 표")
        outer.addWidget(self.grid, 1)
        sessions = QHBoxLayout()
        self.pause_action = button('전체 비활성화', lambda: self.change_sessions(enable=False, all_rows=True))
        self.pause_action.setToolTip('모든 연결을 보관하고 MobaXterm 저장 목록에서 제거합니다.')
        sessions.addWidget(self.pause_action)
        self.resume_action = button('전체 활성화', lambda: self.change_sessions(enable=True, all_rows=True))
        self.resume_action.setToolTip('비활성 연결을 모두 복원하고 세션을 엽니다.')
        sessions.addWidget(self.resume_action)
        sessions.addWidget(label('행별 체크는 Moba 목록에 바로 적용', 'muted'), 1)
        outer.addLayout(sessions)
        hints = QHBoxLayout()
        hints.addWidget(label("Enter 다음 행   Alt+Enter Bastion   ← 행 선택   Shift+↑↓ 여러 행 선택", "muted"), 1)
        outer.addLayout(hints)
        actions = QHBoxLayout()
        actions.addWidget(button("CSV 불러오기", self.import_csv))
        actions.addWidget(button('Moba에서 가져오기', self.import_moba))
        actions.addWidget(button("가져오기", self.import_package))
        export = button("내보내기 (키 포함)", self.export_current_package)
        export.setToolTip("연결의 키 파일을 ZIP에 포함합니다. 내보낸 파일은 암호화되지 않습니다.")
        actions.addWidget(export)
        actions.addStretch(1)
        self.bulk_action = button("일괄 추가", self.register_bulk, "primary")
        actions.addWidget(self.bulk_action)
        outer.addLayout(actions)
        self.pages.addWidget(page)

    def sync_bastion_button(self, expanded):
        self.bastion_rows.blockSignals(True)
        self.bastion_rows.setChecked(expanded)
        self.bastion_rows.setText("Bastion 모두 접기" if expanded else "Bastion 모두 펼치기")
        self.bastion_rows.blockSignals(False)

    def refresh_shared_status(self, message=''):
        bound = self.workspace and self.workspace.path
        title = self.workspace.path.name if bound else '공유 파일을 선택하세요.'
        self.shared_label.setText(title + (' · ' + message if message else ''))
        self.shared_label.setToolTip(str(self.workspace.path) if bound else title)
        self.shared_keys.setEnabled(bool(bound))
        self.shared_save.setEnabled(bool(bound))
        self.shared_save.setText('비교 후 저장' if self.shared_error else '저장')
        self.bulk_action.setText('MobaXterm 반영' if bound else '일괄 추가')
        self.pause_action.setEnabled(bool(bound) and self.registration_thread is None)
        self.resume_action.setEnabled(bool(bound) and self.registration_thread is None)
        self.grid.refresh_states()

    def retain_shared_draft(self):
        if self.workspace and self.workspace.path:
            self.grid.commit_editor()
            self.workspace.remember(self.grid.rows())

    def confirm_replace_input(self):
        self.grid.commit_editor()
        if not any(r.get('host') or r.get('name') for r in self.grid.rows()):
            return True
        return QMessageBox.question(self, '공유 파일 열기',
            '현재 입력을 선택한 파일의 연결로 바꿀까요? 공유 파일의 저장 전 입력은 이 PC에 보관됩니다.',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes

    def bind_shared(self, path, *, create=False):
        if self.registration_thread is not None:
            raise ValueError('MobaXterm 반영이 끝난 뒤 파일을 선택하세요.')
        if not self.confirm_replace_input():
            return
        self.retain_shared_draft()
        # Preserve a previous document's draft before changing the binding.
        cache = self.store.root / 'shared-workspace.json'
        if cache.exists():
            raw = cache.read_bytes()
            digest = __import__('hashlib').sha256(raw).hexdigest()[:24]
            self.store._atomic(self.store.root / ('shared-draft-' + digest + '.json'), raw)
        candidate = shared_file.Workspace(self.store, restore=False)
        if create:
            rows = candidate.create(path)
        else:
            try:
                rows = candidate.open(path)
            except shared_file.KeyReview as exc:
                if QMessageBox.question(self, '공유 키 가져오기', str(exc),
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                    return
                rows = candidate.open(path, accept_keys=True)
        self.workspace = candidate
        self.update_key_context()
        self.saved_key_approvals = set()
        self.shared_keys.setChecked(candidate.include_keys)
        self.grid.history.clear()
        self.grid.set_rows(rows or [core.new_row(self.store.profile)])
        self.grid.refresh_key_states(force=True)
        self.shared_error = ''
        self.refresh_shared_status('연결됨')
        self.select_page(0)

    def open_shared(self):
        path, _ = QFileDialog.getOpenFileName(self, '공유 파일 열기', '', '공유 연결 (*.mobaquick.zip *.zip)')
        if path:
            self.perform(lambda: self.bind_shared(path))

    def create_shared(self):
        path, _ = QFileDialog.getSaveFileName(self, '새 공유 파일', 'Connections.mobaquick.zip', '공유 연결 (*.mobaquick.zip)')
        if path:
            self.perform(lambda: self.bind_shared(path, create=True))

    def change_shared_keys(self, checked):
        if checked:
            text = '이 연결에서 사용하는 키를 공유 파일에 포함할까요? ZIP은 암호화되지 않습니다.'
        else:
            text = '공유 파일에서 키를 제외할까요? 이 PC의 키 파일은 유지됩니다.'
        if QMessageBox.question(self, '공유 키', text, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            self.shared_keys.setChecked(not checked)
            return
        self.workspace.include_keys = checked
        if checked:
            self.workspace.private_keys = []
        self.shared_error = ''
        self.save_shared(manual=True)

    def unlink_shared(self):
        def action():
            if self.registration_thread is not None:
                raise ValueError('MobaXterm 반영이 끝난 뒤 연결을 해제하세요.')
            self.retain_shared_draft()
            if self.workspace and self.workspace.path:
                if QMessageBox.question(self, '연결 해제', '공유 파일 연결을 해제할까요? 파일과 현재 입력은 유지됩니다.',
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                    return
                self.workspace.cache.rename(self.store.root / ('shared-detached-' + __import__('uuid').uuid4().hex + '.json'))
            self.workspace = shared_file.Workspace(self.store)
            self.update_key_context()
            self.shared_error = ''
            self.shared_keys.setChecked(False)
            self.refresh_shared_status()
        self.perform(action)

    def poll_shared(self):
        if not self.workspace or not self.workspace.path or self.registration_thread is not None or self.moba_reviewing:
            return
        # Do not commit or replace the user's active cell from a timer.
        if self.grid.state() == QAbstractItemView.State.EditingState or self.grid.drag_seed:
            return
        if QApplication.activeModalWidget() is not None:
            return
        if self.shared_error and self.grid.rows() == self.shared_error_snapshot:
            self.perform(self.retain_shared_draft)
            return
        self.save_shared()

    def save_shared(self, *, manual=False, expected_hash=None, approved_keys=()):
        if not self.workspace or not self.workspace.path:
            return False
        if self.registration_thread is not None:
            return False
        choices, accept_keys, allow_empty, reviewed_hash = {}, False, False, expected_hash
        if manual:
            self.grid.commit_editor()
        snapshot = self.grid.rows()
        try:
            approved = self.review_key_paths(shared_file.clean(snapshot), approved_keys) if manual else set(getattr(self, 'saved_key_approvals', ()))
            if approved is None:
                return False
            if manual and self.workspace.base and not shared_file.clean(snapshot):
                allow_empty = QMessageBox.question(self, '모든 연결 삭제', '공유 파일의 모든 연결을 삭제할까요?',
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes
                if not allow_empty:
                    return False
            while True:
                try:
                    rows = self.workspace.sync(snapshot, choices=choices, accept_keys=accept_keys,
                                               allow_empty=allow_empty, reviewed_hash=reviewed_hash, skip_keys=approved)
                    break
                except shared_file.KeyReview as exc:
                    if not manual or QMessageBox.question(self, '공유 키 확인', str(exc) + '\n키를 이 PC에 가져오고 공유할까요?',
                            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                            QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                        raise
                    accept_keys = True
                    reviewed_hash = exc.document_hash
                    self.workspace.include_keys = True
                    self.shared_keys.setChecked(True)
                except shared_file.MergeConflict as exc:
                    if not manual:
                        raise
                    for conflict in exc.conflicts:
                        dialog = QMessageBox(self)
                        dialog.setWindowTitle('연결 변경 비교')
                        dialog.setText(conflict.key[1] + ' — 사용할 변경을 선택하세요.')
                        def describe(row):
                            return '삭제됨' if row is None else '\n'.join(core.HEADERS[core.FIELDS.index(f)] + ': ' + row[f] for f in core.FIELDS)
                        dialog.setDetailedText('이 PC\n' + describe(conflict.local) + '\n\n공유 파일\n' + describe(conflict.remote))
                        own = dialog.addButton('이 PC 변경', QMessageBox.ButtonRole.AcceptRole)
                        remote = dialog.addButton('공유 파일 변경', QMessageBox.ButtonRole.ActionRole)
                        dialog.addButton(QMessageBox.StandardButton.Cancel)
                        dialog.exec()
                        if dialog.clickedButton() not in (own, remote):
                            return False
                        choices[conflict.key] = 'local' if dialog.clickedButton() == own else 'remote'
                    reviewed_hash = exc.document_hash
            # Preserve empty templates and avoid resetting focus/selection when unchanged.
            templates = [r for r in snapshot if not r.get('host') and not r.get('name')]
            repaired = any(core.key_paths.was_repaired(core.expand_key_path(r.get(f, '')))
                           for r in snapshot for f in portable.KEY_FIELDS)
            if rows != shared_file.clean(snapshot) or repaired:
                self.grid.set_rows(rows + templates or [core.new_row(self.store.profile)])
                self.grid.refresh_key_states(force=True)
            self.shared_error = ''
            self.saved_key_approvals = approved
            self.refresh_shared_status('저장됨')
            if manual:
                self.set_status('공유 파일에 저장했습니다.')
            return True
        except (OSError, ValueError) as exc:
            self.shared_error = str(exc)
            self.shared_error_snapshot = copy.deepcopy(snapshot)
            self.refresh_shared_status('확인 필요')
            self.set_status(str(exc), True)
            return False

    def export_current_package(self):
        def action():
            self.grid.commit_editor()
            rows = self.grid.rows()
            self.export_package_rows(rows)
        self.perform(action)

    def export_package_rows(self, rows):
        rows = core.validate_batch(rows)
        approved = self.review_key_paths(rows)
        if approved is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "연결 내보내기 — 키 파일 포함", "연결.mobaquick.zip", "연결 묶음 (*.mobaquick.zip *.zip)")
        if path:
            result = portable.export_bundle(path, rows, overwrite=True, allow_missing_keys=approved)
            self.set_status(f"연결 {result['connections']}개와 키 {result['keys']}개를 내보냈습니다.")

    def import_package(self):
        if self.workspace and self.workspace.path:
            self.open_shared()
            return
        if self.registration_thread is not None:
            self.set_status("세션 추가가 끝난 뒤 가져오세요.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "연결 가져오기", "", "연결 묶음 (*.mobaquick.zip *.zip);;모든 파일 (*)")
        if not path:
            return
        def action():
            bundle = portable.read_bundle(path)
            text = f"연결 {len(bundle.rows)}개와 키 {len(bundle.keys)}개를 가져올까요?\n현재 입력 표를 바꿉니다. 키는 이 PC에 보관됩니다."
            if QMessageBox.question(self, "연결 가져오기", text, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.Yes) != QMessageBox.StandardButton.Yes:
                return
            rows = portable.install_bundle(bundle, self.store)
            self.grid.remember()
            self.grid.bastion_visible = False
            self.grid.expanded_rows.clear()
            self.grid.set_rows(rows)
            self.grid.refresh_key_states(force=True)
            self.select_page(0)
            self.set_status(f"연결 {len(rows)}개를 가져왔습니다. 확인 후 일괄 추가하세요.")
        self.perform(action)

    def choose_moba_conflict(self, incoming, matches):
        dialog = MobaConflictDialog(incoming, matches, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            return dialog.decision
        return 'cancel', None

    def import_moba(self):
        if not self.workspace or not self.workspace.path:
            self.set_status('공유 파일을 열거나 새로 만든 뒤 Moba 세션을 가져오세요.', True)
            return
        if self.registration_thread is not None:
            self.set_status('MobaXterm 반영이 끝난 뒤 가져오세요.', True)
            return
        self.moba_reviewing = True
        try:
            self.grid.commit_editor()
            original = __import__('hashlib').sha256(shared_file.read(self.workspace.path)[0]).hexdigest()
            path, message = None, ''
            try:
                path = integration.find_import_ini(self.store.state['moba_exe'], self.store.state.get('moba_target'),
                                                    getattr(self.hotkey, 'last_moba_pid', None))
            except (ValueError, OSError) as exc:
                message = str(exc)
            dialog = MobaImportDialog(self, path, message)
            if dialog.exec() == QDialog.DialogCode.Accepted and dialog.snapshot:
                self.apply_moba_import(dialog.snapshot, dialog.mode.currentData(), original)
        except (ValueError, OSError) as exc:
            self.set_status(str(exc), True)
        finally:
            self.moba_reviewing = False

    def apply_moba_import(self, snapshot, mode, document_hash):
        snapshot.verify()
        before = self.grid.rows()
        try:
            result = moba_import.plan_import(shared_file.clean(before) if mode == 'missing' else [],
                                            snapshot.rows, mode, self.choose_moba_conflict)
        except moba_import.ImportCancelled:
            return False
        title = '현재 목록 덮어쓰기' if mode == 'replace' else '없는 연결 가져오기'
        text = f'공유 파일의 연결 목록을 {len(result)}개로 저장할까요?'
        if mode == 'replace':
            text += '\n현재 목록을 Moba에서 가져온 목록으로 바꿉니다.'
        if snapshot.skipped:
            text += f'\nSSH/RDP 이외의 방식 {snapshot.skipped}개는 제외합니다.'
        if QMessageBox.question(self, title, text, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return False
        private_keys = list(self.workspace.private_keys)
        if self.workspace.include_keys:
            # Reading a connection is not consent to publish its private key.
            consented = {core.key_identity(r[f]) for r in self.workspace.draft for f in portable.KEY_FIELDS
                         if r.get(f) and core.key_identity(r[f]) not in private_keys}
            new_keys = {core.key_identity(r[f]) for r in result for f in portable.KEY_FIELDS
                        if r[f] and core.key_identity(r[f]) not in consented}
            if new_keys and QMessageBox.question(self, '가져오는 키 공유',
                    '가져온 연결의 새 키도 공유 파일에 포함할까요?\n아니요를 선택하면 해당 키 경로는 이 PC에만 보관합니다.',
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) == QMessageBox.StandardButton.No:
                private_keys = list(set(private_keys) | new_keys)
            else:
                private_keys = [p for p in private_keys if p not in new_keys]
        snapshot.verify()
        if __import__('hashlib').sha256(shared_file.read(self.workspace.path)[0]).hexdigest() != document_hash:
            raise ValueError('비교 중 공유 파일이 변경됐습니다. 현재 입력을 보존했습니다. 다시 가져오세요.')
        self.store._atomic(self.store.root / 'moba-import-previous.json',
                           __import__('json').dumps(before, ensure_ascii=False, indent=2).encode('utf-8'))
        self.workspace.private_keys = private_keys
        self.grid.remember()
        self.grid.set_rows(result)
        if not self.save_shared(manual=True, expected_hash=document_hash):
            return False
        self.set_status(f'Moba 세션 가져오기 완료 · 현재 연결 {len(result)}개')
        return True

    def make_settings(self):
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        top = QHBoxLayout()
        top.addWidget(label("기본값 설정", "title"), 1)
        self.settings_protocol = QComboBox()
        self.settings_protocol.addItems(["SSH", "RDP"])
        self.settings_protocol.setAccessibleName("기본값 연결 방식")
        top.addWidget(self.settings_protocol)
        outer.addLayout(top)
        exe_row = QHBoxLayout()
        self.exe_field = line("MobaXterm 실행 파일")
        self.exe_field.setAccessibleName("MobaXterm 실행 파일")
        exe_row.addWidget(self.exe_field, 1)
        exe_row.addWidget(button("실행 파일 선택", self.pick_exe))
        outer.addLayout(exe_row)
        outer.addWidget(label('EagerSync 폴더 · 이 PC', 'muted'))
        cloud_row = QHBoxLayout()
        self.eagersync_field = line('자동 인식 · 찾지 못하면 EagerSync 폴더를 선택하세요')
        self.eagersync_field.setReadOnly(True)
        self.eagersync_field.setAccessibleName('이 PC의 EagerSync 폴더')
        cloud_row.addWidget(self.eagersync_field, 1)
        cloud_row.addWidget(button('폴더 선택', self.pick_eagersync))
        cloud_row.addWidget(button('자동 찾기', lambda: self.set_eagersync_root('')))
        outer.addLayout(cloud_row)
        self.eagersync_field.setText(core.key_paths.root_label())
        self.eagersync_field.setToolTip('Nextcloud 설정 또는 공유 파일 위치에서 자동 인식합니다. 선택한 폴더는 이 PC에만 저장합니다.')
        shell, box = card()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.settings_form = ConnectionForm()
        self.settings_form.fields["name"].setDisabled(True)
        self.settings_form.fields["name"].setPlaceholderText("연결 이름은 IP로 자동 생성")
        scroll.setWidget(self.settings_form)
        box.addWidget(scroll, 1)
        outer.addWidget(shell, 1)
        self.settings_draft = copy.deepcopy(self.store.profile)
        self.settings_kind = "SSH"
        self.settings_protocol.currentTextChanged.connect(self.switch_settings_kind)
        foot = QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(button("기본값 저장", self.save_settings, "primary"))
        outer.addLayout(foot)
        self.pages.addWidget(page)

    def refresh_profiles(self):
        self.profiles.blockSignals(True)
        self.profiles.clear()
        for name in self.store.state["profiles"]:
            self.profiles.addItem(name)
        self.profiles.setCurrentText(self.store.state["active_profile"])
        self.profiles.blockSignals(False)

    def update_key_context(self):
        core.configure_key_paths(self.store.state, self.workspace.path if self.workspace else None)
        if hasattr(self, 'eagersync_field'):
            self.eagersync_field.setText(core.key_paths.root_label())
        if self.workspace:
            self.workspace.private_keys = core.migrate_key_identities(self.workspace.private_keys)
        self.grid.refresh_key_states(force=True)
        for picker in self.findChildren(KeyPicker):
            if not picker.closed:
                picker.refresh_validation()

    def pick_eagersync(self):
        path = QFileDialog.getExistingDirectory(self, '이 PC의 EagerSync 폴더 선택', core.key_paths.root_label())
        if path:
            self.set_eagersync_root(path)

    def set_eagersync_root(self, path):
        def action():
            if self.registration_thread is not None:
                raise ValueError('MobaXterm 반영이 끝난 뒤 폴더를 선택하세요.')
            if path and (not Path(path).is_absolute() or not Path(path).is_dir()):
                raise ValueError('이 PC에서 동기화된 EagerSync 폴더를 선택하세요.')
            self.grid.commit_editor()
            # Keep portable references when switching an arbitrarily named root.
            draft = self.settings_form.get_row()
            expanded = self.settings_form.jump_expand.isChecked()
            self.settings_draft[self.settings_kind] = {f: draft.get(f, '') for f in core.DEFAULTS[self.settings_kind]}
            previous = self.store.state.get('eagersync_root', '')
            former = list(self.store.state.get('eagersync_former_roots', []))
            prior = {key: copy.deepcopy(self.store.state[key]) for key in ('eagersync_root', 'eagersync_former_roots') if key in self.store.state}
            history = list(dict.fromkeys([*former, *([previous] if previous else [])]))
            self.store.state['eagersync_root'] = str(path)
            self.store.state['eagersync_former_roots'] = history
            try:
                self.store.save()
            except Exception:
                for key in ('eagersync_root', 'eagersync_former_roots'):
                    if key in prior:
                        self.store.state[key] = prior[key]
                    else:
                        self.store.state.pop(key, None)
                raise
            self.update_key_context()
            self.settings_form.set_row({'protocol': self.settings_kind, **self.settings_draft[self.settings_kind]})
            self.settings_form.jump_expand.setChecked(expanded)
            self.set_status('EagerSync 키 경로를 이 PC의 폴더에 연결했습니다.' if path else 'EagerSync 폴더를 자동으로 찾습니다.')
        self.perform(action)

    def refresh_key_status(self):
        if not self.isVisible() or self.registration_thread is not None:
            return
        self.grid.refresh_key_states(force=True)
        for picker in self.findChildren(KeyPicker):
            if picker.isVisible() and not picker.closed:
                picker.refresh_validation()

    def apply_theme(self):
        tokens = themes.apply(QApplication.instance(), STYLE, self.store.state['theme'], self.store.state['custom_accent'])
        self.setProperty('mobaTheme', tokens)
        self.grid.viewport().update()
        self.grid.refresh_key_states()
        for picker in self.findChildren(KeyPicker):
            if not picker.closed:
                picker.refresh_validation()
        if self.status.text():
            self.set_status(self.status.text(), getattr(self, 'status_error', False))

    def change_theme(self):
        try:
            self.store.set_theme(self.theme_picker.currentData())
        except (ValueError, OSError) as exc:
            self.theme_picker.blockSignals(True)
            self.theme_picker.setCurrentIndex(self.theme_picker.findData(self.store.state['theme']))
            self.theme_picker.blockSignals(False)
            self.set_status(str(exc), True)
            return
        self.apply_theme()

    def pick_theme_color(self):
        chosen = QColorDialog.getColor(QColor(self.store.state['custom_accent']), self, '테마 색상 선택')
        if not chosen.isValid():
            return
        def action():
            self.store.set_theme('custom', chosen.name())
            self.theme_picker.blockSignals(True)
            self.theme_picker.setCurrentIndex(self.theme_picker.findData('custom'))
            self.theme_picker.blockSignals(False)
            self.apply_theme()
        self.perform(action)

    def change_profile(self, name):
        if not name:
            return
        self.store.state["active_profile"] = name
        self.store.save()
        rows = self.grid.rows()
        self.grid.set_rows([r if r["host"] else core.new_row(self.store.profile, r["protocol"] if r["protocol"] in core.DEFAULTS else "SSH") for r in rows])
        self.settings_draft = copy.deepcopy(self.store.profile)
        self.settings_kind = self.settings_protocol.currentText()
        self.settings_form.set_row({"protocol": self.settings_kind, **self.settings_draft[self.settings_kind]})
        self.set_status(f"{name} 기본값을 적용했습니다. 이미 입력한 일괄 행은 유지됩니다.")

    def new_profile(self):
        name, accepted = QInputDialog.getText(self, "기본값 추가", "프로필 이름")
        if accepted and name.strip():
            name = name.strip()
            if name in self.store.state["profiles"]:
                self.set_status("같은 이름의 프로필이 있습니다.", True)
                return
            self.store.state["profiles"][name] = copy.deepcopy(self.store.profile)
            self.store.state["active_profile"] = name
            self.store.save()
            self.refresh_profiles()
            self.select_page(1)


    def select_page(self, index):
        self.pages.setCurrentIndex(index)
        if index == 0:
            QTimer.singleShot(0, self.grid.setFocus)
        else:
            self.settings_draft = copy.deepcopy(self.store.profile)
            self.settings_kind = self.settings_protocol.currentText()
            self.settings_form.set_row({"protocol": self.settings_kind, **self.settings_draft[self.settings_kind]})

    def switch_settings_kind(self, kind):
        row = self.settings_form.get_row()
        self.settings_draft[self.settings_kind] = {f: row.get(f, "") for f in core.DEFAULTS[self.settings_kind]}
        self.settings_kind = kind
        self.settings_form.set_row({"protocol": kind, **self.settings_draft[kind]})

    def save_settings(self):
        def action():
            row = self.settings_form.get_row()
            self.settings_draft[self.settings_kind] = {f: row.get(f, "") for f in core.DEFAULTS[self.settings_kind]}
            rows = [core.normalize({**values, 'protocol': kind, 'host': '192.0.2.1'}) for kind, values in self.settings_draft.items()]
            if self.review_key_paths(rows) is None:
                return
            for row in rows:
                kind = row['protocol']
                self.settings_draft[kind] = {f: row[f] for f in core.DEFAULTS[kind]}
            exe = self.exe_field.text().strip().strip('"')
            if exe:
                core.launch_arguments(exe, self.store.root / "placeholder.ini")
            self.store.state["profiles"][self.store.state["active_profile"]] = copy.deepcopy(self.settings_draft)
            self.store.state["moba_exe"] = exe
            self.store.save()
            self.update_key_context()
            if self.hotkey:
                self.hotkey.selected_moba = exe
            self.change_profile(self.store.state["active_profile"])
            self.set_status("기본값을 저장했습니다. 다음 연결부터 자동으로 채워집니다.")
            self.select_page(0)
        self.perform(action)


    def pick_exe(self):
        path, _ = QFileDialog.getOpenFileName(self, "MobaXterm 실행 파일 선택", "", "MobaXterm (*.exe)")
        if path:
            self.exe_field.setText(path.replace("/", "\\"))

    def perform(self, callback):
        try:
            callback()
        except (ValueError, OSError) as exc:
            self.set_status(str(exc), True)
            return False
        return True

    @Slot(str)
    def set_status(self, text, error=False):
        self.status_error = error
        self.status.setText(text)
        self.status.setVisible(bool(text))
        self.status.setStyleSheet('color:' + themes.color(self, '#ffb1c8' if error else '#b9afd0').name() + ';')

    def paused_identities(self):
        if self.workspace and self.workspace.path:
            return session_state.disabled(self.store, self.workspace.path)
        return set()

    def review_key_paths(self, rows, approved=()):
        missing = core.missing_key_files(rows)
        approved = set(approved) & {core.key_identity(issue['path']) for issue in missing}
        issues = [issue for issue in missing if core.key_identity(issue['path']) not in approved]
        if not issues:
            return approved
        details = '\n\n'.join(f"{issue['row']}행 · {issue['name']} · {core.HEADERS[core.FIELDS.index(issue['field'])]}\n{issue['path']}" for issue in issues)
        dialog = QMessageBox(QMessageBox.Icon.Warning, '키 파일 경로 확인',
            f'키 경로 {len(issues)}곳에서 파일을 찾을 수 없거나 접근할 수 없습니다.\n\n' + details[:1400] +
            '\n\n확인을 누르면 입력한 경로를 유지하고 다음 단계로 진행합니다.\n찾지 못한 키 파일은 공유 파일·내보내기에 포함하지 않습니다.',
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel, self)
        dialog.setDefaultButton(QMessageBox.StandardButton.Cancel)
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setDetailedText(details)
        if dialog.exec() != QMessageBox.StandardButton.Ok:
            return None
        return approved | {core.key_identity(issue['path']) for issue in issues}

    def row_paused(self, row):
        try:
            return session_state.identity(row) in self.paused_identities()
        except ValueError:
            return False

    def migrate_paused_name(self, before, after):
        if not self.workspace or not self.workspace.path or len(before) != len(after):
            return
        excluded = self.paused_identities()
        updated = set(excluded)
        for old, new in zip(before, after):
            try:
                old_key, new_key = session_state.identity(old), session_state.identity(new)
                if old_key in excluded and old_key != new_key:
                    updated.discard(old_key)
                    updated.add(new_key)
            except ValueError:
                continue
        if updated != excluded:
            self.perform(lambda: session_state.save_disabled(self.store, self.workspace.path, updated))

    def change_sessions(self, *, enable, indices=None, all_rows=False):
        def action():
            if self.registration_thread is not None:
                raise ValueError('진행 중인 MobaXterm 반영이 끝난 뒤 다시 시도하세요.')
            if not self.workspace or not self.workspace.path:
                raise ValueError('공유 파일을 열거나 새로 만든 뒤 연결을 선택하세요.')
            self.grid.commit_editor()
            chosen = (list(range(self.grid.logical_count())) if all_rows else
                      indices if indices is not None else sorted({i.row() // 2 for i in self.grid.selectedIndexes()}))
            if not chosen:
                raise ValueError('표에서 적용할 연결을 먼저 선택하세요.')
            rows = self.grid.rows()
            selected = core.validate_batch([rows[i] for i in chosen])
            if all_rows and enable:
                selected = [row for row in selected if self.row_paused(row) == enable]
            elif not enable and not all_rows:
                selected = [row for row in selected if not self.row_paused(row)]
            if not selected:
                self.set_status('모든 연결이 이미 활성 상태입니다.' if enable else '선택한 연결이 비어 있거나 이미 비활성 상태입니다.')
                return
            # A local activation choice must not serialize/revalidate every
            # connection or publish unrelated keys before acting on this row.
            self.workspace.remember(self.grid.rows())
            approved = self.review_key_paths(selected) if enable else set()
            if approved is None:
                return
            title = '활성화 후 열기' if enable else '비활성화'
            message = (f'선택한 {len(selected)}개 연결을 MobaXterm에 복원하고 열까요?' if enable else
                       f'선택한 {len(selected)}개 연결을 MobaXterm 저장 목록에서 제거할까요?\n연결 정보는 공유 파일에 보관됩니다.')
            message += '\n\n목록을 갱신하기 위해 MobaXterm을 정상 종료한 뒤 다시 엽니다. 작업 중인 연결을 먼저 마무리하세요.'
            if not self.dry_run and QMessageBox.question(self, title, message,
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            self.start_registration([], operation={'enable': enable, 'selected': selected}, approved_keys=approved)
        self.perform(action)
        self.grid.refresh_states()

    def review_moba_conflict(self, conflict):
        def describe(row):
            if row is None:
                return '공유 목록에서 삭제됨'
            return '\n'.join(core.HEADERS[core.FIELDS.index(field)] + ': ' + str(row.get(field, ''))
                             for field in core.FIELDS if row.get(field))
        dialog = QMessageBox(self)
        dialog.setWindowTitle('MobaXterm 연결 변경 확인')
        dialog.setIcon(QMessageBox.Icon.Warning)
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        duplicate = conflict.record_count > 1
        dialog.setText(conflict.existing['name'] + ('\n같은 폴더와 이름의 Moba 세션이 ' + str(conflict.record_count) + '개 있습니다.'
                                                   if duplicate else '\nMobaXterm에 저장된 정보가 다릅니다. 사용할 변경을 선택하세요.'))
        replacement = '기존 항목들을 백업하고 공유 정보 하나로 정리합니다.' if conflict.wanted else '기존 항목들을 백업하고 저장 목록에서 제거합니다.'
        dialog.setInformativeText(('공유 변경 적용: ' + replacement + '\n'
                                   '이 연결 건너뛰기: 기존 항목들을 모두 보존하고 나머지 연결은 계속 반영합니다.')
                                  if duplicate else '공유 변경을 적용하거나 이 연결을 건너뛰고 나머지만 반영할 수 있습니다.')
        current = '\n\n'.join(('현재 MobaXterm ' + str(index + 1) + ' [' + conflict.sections[index] + ']\n' if duplicate else '현재 MobaXterm\n') + describe(row)
                               for index, row in enumerate(conflict.existing_records))
        dialog.setDetailedText('공유 정보\n' + describe(conflict.wanted) + '\n\n' + current)
        replace = dialog.addButton('공유 변경 적용', QMessageBox.ButtonRole.AcceptRole)
        keep = dialog.addButton('이 연결 건너뛰기', QMessageBox.ButtonRole.ActionRole)
        cancel = dialog.addButton('취소', QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(cancel)
        dialog.exec()
        if dialog.clickedButton() == replace:
            return {'action': 'replace', 'sha256': conflict.record_sha256}
        if dialog.clickedButton() == keep:
            return {'action': 'keep', 'sha256': conflict.record_sha256}
        return None

    def start_registration(self, rows, *, operation=None, approved_keys=()):
        if self.registration_thread is not None:
            self.set_status("세션 추가가 진행 중입니다.")
            return
        bound = bool(self.workspace and self.workspace.path)
        if not bound and not self.dry_run:
            raise ValueError('공유 파일을 열거나 새로 만든 뒤 MobaXterm에 반영하세요.')
        if self.dry_run:
            if operation:
                rows, _, excluded = session_state.plan(self.workspace.applied, operation['selected'],
                                                        self.paused_identities(), enable=operation['enable'])
                session_state.save_disabled(self.store, self.workspace.path, excluded)
            if bound:
                self.workspace.applied = copy.deepcopy(rows)
                self.workspace.remember(self.grid.rows())
            elif rows:
                approved = self.review_key_paths(rows, approved_keys)
                if approved is None:
                    return
                self.store.add(rows, allow_missing_keys=approved)
            self.set_status(f"{len(rows)}개 세션을 추가했습니다.")
            self.grid.refresh_states()
            return
        preferred = getattr(self.hotkey, "last_moba_pid", None)
        target = integration.find_target(self.store.state["moba_exe"], self.store.state.get("moba_target"), preferred)
        # Check the local history before closing the user's original application.
        existing = {(c["folder"].casefold(), c["name"].casefold()): c for c in self.store.state["connections"]}
        for row in rows:
            old = existing.get((row["folder"].casefold(), row["name"].casefold()))
            if old and old != row and not bound:
                raise ValueError(f"{row['name']}: 같은 이름의 등록 기록이 있습니다.")
        managed = None
        if bound:
            saved_target = self.workspace.applied_target
            same_target = saved_target and all(core.path_identity(saved_target[k]) == core.path_identity(target.to_dict()[k])
                                               for k in ('ini', 'session_file'))
            managed = copy.deepcopy(self.workspace.applied) if same_target else []
        if operation:
            rows, managed, excluded = session_state.plan(managed or [], operation['selected'],
                                                        self.paused_identities(), enable=operation['enable'])
            operation = {**operation, 'excluded': excluded}
        review_rows = (operation['selected'] if operation['enable'] else []) if operation else rows
        approved = set() if operation and not operation['enable'] else self.review_key_paths(review_rows, approved_keys)
        if approved is None:
            return
        decisions = {}
        scope = {('resume' if operation['enable'] else 'pause'): operation['selected']} if operation else {}
        disabled = [] if operation else [row for row in shared_file.clean(self.grid.rows()) if self.row_paused(row)]
        if disabled:
            scope['disabled'] = disabled
        while True:
            try:
                integration.preview_registration(target, rows, managed, decisions=decisions, **scope)
                break
            except integration.BookmarkConflict as conflict:
                choice = self.review_moba_conflict(conflict)
                if choice is None:
                    self.set_status('MobaXterm 반영을 취소했습니다.')
                    return
                decisions[conflict.key] = choice
        self.bulk_action.setEnabled(False)
        self.pause_action.setEnabled(False)
        self.resume_action.setEnabled(False)
        self.grid.setEnabled(False)
        self.centralWidget().setEnabled(False)
        self.set_status('MobaXterm 저장 목록을 갱신합니다.')
        thread = QThread(self)
        worker = RegistrationWorker(target, rows, self.store.root, managed, operation, approved, decisions, disabled)
        worker.moveToThread(thread)
        self.registration_thread, self.registration_worker = thread, worker
        self.registration_rows = copy.deepcopy(rows)
        self.registration_operation = operation
        thread.started.connect(worker.run)
        worker.progress.connect(self.set_status)
        worker.finished.connect(self.registration_finished)
        worker.failed.connect(self.registration_failed)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(self.registration_cleaned)
        thread.start()

    @Slot(object)
    def registration_finished(self, result):
        try:
            self.store.state["moba_target"] = result["target"]
            operation = self.registration_operation
            skipped = {tuple(key) for key in result.get('skipped', [])}
            self.registration_rows = [row for row in self.registration_rows if session_state.identity(row) not in skipped]
            if operation:
                session_state.save_disabled(self.store, self.workspace.path, operation['excluded'])
            if self.workspace and self.workspace.path:
                self.workspace.applied = copy.deepcopy(self.registration_rows)
                self.workspace.applied_target = result['target']
                self.store.state.setdefault('shared_applied', {})[core.path_identity(self.workspace.path)] = {
                    'target': result['target'], 'rows': copy.deepcopy(self.registration_rows)}
                self.workspace.remember(self.grid.rows())
                self.store.save()
            else:
                self.store.add(self.registration_rows, allow_missing_keys=self.registration_worker.allow_missing_keys)
            if operation:
                if operation['enable']:
                    self.set_status(f"활성화 완료. 세션 {result.get('open_requested', 0)}개 열기를 요청했습니다." +
                                    (f' 충돌 {len(skipped)}개는 기존 Moba 정보를 유지했습니다.' if skipped else '') +
                                    (' 열기 실패: ' + result['open_error'] if result.get('open_error') else ''),
                                    bool(result.get('open_error')))
                else:
                    self.set_status(f"{len(operation['selected'])}개 세션을 MobaXterm 목록에서 제거했습니다. 연결은 보관되며 빈 폴더는 남을 수 있습니다.")
            else:
                self.set_status(f"기존 MobaXterm에 {len(self.registration_rows)}개 세션을 반영했습니다." +
                                (f' 비활성 {len(self.registration_worker.disabled)}개는 저장 목록에서 제외했습니다.' if self.registration_worker.disabled else '') +
                                (f' 충돌 {len(skipped)}개는 기존 Moba 정보를 유지했습니다.' if skipped else ''))
        except (ValueError, OSError) as exc:
            self.set_status("MobaXterm 반영 완료. 도구 기록 저장 실패: " + str(exc), True)
        self.registration_thread.quit()

    @Slot(str)
    def registration_failed(self, message):
        self.set_status(message, True)
        self.registration_thread.quit()

    @Slot()
    def registration_cleaned(self):
        thread = self.registration_thread
        self.registration_thread = self.registration_worker = None
        self.registration_operation = None
        self.grid.setEnabled(True)
        self.centralWidget().setEnabled(True)
        self.bulk_action.setEnabled(True)
        self.refresh_shared_status()
        thread.deleteLater()


    def register_bulk(self):
        def action():
            self.grid.commit_editor()
            if self.workspace and self.workspace.path and not self.save_shared(manual=True):
                return
            if self.workspace and self.workspace.path:
                rows = [row for row in shared_file.clean(self.grid.rows()) if not self.row_paused(row)]
                if rows:
                    rows = core.validate_batch(rows)
                if not rows and not self.workspace.applied:
                    if not any(self.row_paused(row) for row in shared_file.clean(self.grid.rows())):
                        raise ValueError('공유 파일에 연결을 추가하세요.')
                if self.workspace.applied and rows != self.workspace.applied and not self.dry_run:
                    if QMessageBox.question(self, 'MobaXterm 반영',
                            '이 공유 파일에서 이전에 반영한 연결의 수정·삭제도 적용할까요? 다른 세션은 유지됩니다.',
                            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                            QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                        return
            else:
                rows = core.validate_batch(self.grid.rows())
            self.start_registration(rows, approved_keys=self.saved_key_approvals if self.workspace and self.workspace.path else ())
        self.perform(action)

    def change_bulk_kind(self, kind):
        if hasattr(self, "grid"):
            self.grid.remember()
            self.grid.set_rows([r if r["host"] else core.new_row(self.store.profile, kind) for r in self.grid.rows()])

    def primary_action(self):
        {0: self.register_bulk, 1: self.save_settings}[self.pages.currentIndex()]()

    def import_csv(self):
        path, _ = QFileDialog.getOpenFileName(self, "CSV 불러오기", "", "CSV (*.csv)")
        if not path:
            return
        def action():
            raw = Path(path).read_bytes()
            if len(raw) > 2_000_000:
                raise ValueError("CSV 파일은 2MB 이하만 불러올 수 있습니다.")
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("cp949")
            aliases = dict(zip(core.HEADERS, core.FIELDS))
            aliases.update({"IP": "host", "IP / 호스트": "host", "호스트": "host", "유형": "protocol", "세션명": "name", "키경로": "key_path"})
            reader = csv.DictReader(text.splitlines())
            rows = []
            for source in reader:
                mapped = {aliases.get(k, k): str(v or "") for k, v in source.items() if k}
                kind = mapped.get("protocol", "SSH").upper() or "SSH"
                if kind not in core.DEFAULTS:
                    raise ValueError("CSV의 방식은 SSH 또는 RDP여야 합니다.")
                rows.append({**core.new_row(self.store.profile, kind), **mapped, "protocol": kind})
                if len(rows) > 2000:
                    raise ValueError("CSV는 최대 2,000행까지 가능합니다.")
            if not rows or not any(r.get("host") for r in rows):
                raise ValueError("CSV에 IP / 호스트 또는 host 열이 필요합니다.")
            self.grid.remember()
            self.grid.set_rows(rows)
            self.set_status(f"{len(rows)}행을 불러왔습니다. 수정 후 일괄 등록하세요.")
        self.perform(action)

    def export_rows(self, rows):
        path, _ = QFileDialog.getSaveFileName(self, "세션 파일 내보내기", "Quick Connect.mxtsessions", "MobaXterm 세션 (*.mxtsessions)")
        if path:
            raw = core.export_bytes(rows)
            # Save dialog provides the explicit overwrite confirmation.
            Path(path).write_bytes(raw)
            self.set_status("세션 파일을 저장했습니다. MobaXterm의 세션 가져오기에 사용할 수 있습니다.")

    def export_bulk(self):
        def action():
            self.grid.commit_editor()
            rows = core.validate_batch(self.grid.rows())
            if self.review_key_paths(rows) is not None:
                self.export_rows(rows)
        self.perform(action)

    def export_saved(self):
        if not self.store.state["connections"]:
            self.set_status("등록한 연결이 없습니다.", True)
            return
        self.perform(lambda: self.export_rows(self.store.state["connections"]))

    def show_popup(self):
        if self.isVisible() and self.isActiveWindow():
            self.hide()
            return
        self.showNormal()
        reveal_window(int(self.winId()))
        self.raise_()
        self.activateWindow()
        if self.pages.currentIndex() == 0:
            self.grid.setFocus()

    def escape(self):
        if self.grid.drag_seed:
            self.grid.cancel_fill()
        else:
            self.hide()

    def quit_app(self):
        if self.update_dialog and self.update_dialog.busy:
            self.update_dialog.reject()
            self.set_status('업데이트 작업을 취소하고 있습니다. 끝난 뒤 종료하세요.')
            return
        if self.registration_thread is not None:
            self.set_status("세션 추가가 끝난 뒤 종료해주세요.")
            return
        if not self.perform(self.retain_shared_draft):
            return
        self.quitting = True
        if self.hotkey:
            self.hotkey.stop()
        if self.tray:
            self.tray.hide()
        QApplication.instance().quit()

    def closeEvent(self, event):
        if self.update_dialog and self.update_dialog.busy:
            self.update_dialog.reject(); event.ignore(); return
        if self.registration_thread is not None:
            self.hide()
            event.ignore()
            return
        if self.tray and not self.quitting:
            self.hide()
            event.ignore()
        else:
            if not self.perform(self.retain_shared_draft):
                event.ignore()
                return
            self.key_status_timer.stop()
            if self.hotkey:
                self.hotkey.stop()
            event.accept()

    def show_updates(self):
        if self.registration_thread is not None:
            self.set_status('MobaXterm 반영이 끝난 뒤 업데이트를 확인하세요.', True); return
        if self.update_dialog:
            self.update_dialog.show(); self.update_dialog.raise_(); self.update_dialog.activateWindow(); return
        from update_dialog import UpdateDialog
        self.update_dialog = UpdateDialog(self, self.install_update)
        self.update_dialog.finished.connect(self.updates_closed)
        self.update_dialog.show()

    def updates_closed(self):
        dialog = self.update_dialog; self.update_dialog = None
        if dialog: dialog.deleteLater()

    def install_update(self, bundle):
        if self.registration_thread is not None:
            raise ValueError('MobaXterm 반영이 끝난 뒤 업데이트를 설치하세요.')
        def preserve():
            self.grid.commit_editor()
            if self.workspace and self.workspace.path:
                self.retain_shared_draft()
            else:
                self.store.state['update_resume_rows'] = self.grid.rows()
                self.store.save()
        if not self.perform(preserve):
            raise ValueError('현재 입력을 보관하지 못했습니다. 오류를 확인한 뒤 다시 설치하세요.')
        updates.launch_install(bundle, os.getpid())
        self.quitting = True
        if self.hotkey: self.hotkey.stop()
        if self.tray: self.tray.hide()
        QApplication.instance().quit()
        return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-hotkey", action="store_true")
    parser.add_argument("--no-tray", action="store_true")
    parser.add_argument("--hidden", action="store_true")
    args = parser.parse_args()
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Moba Quick Connect")
    app.setOrganizationName("MobaQuickConnect")
    configure_application(app)
    app.setWindowIcon(icon())
    app.setQuitOnLastWindowClosed(False)
    instance_name = "MobaQuickConnect-" + str(os.getlogin()) if os.name == "nt" else "MobaQuickConnect"
    server = QLocalServer()
    socket = QLocalSocket()
    if not args.dry_run:
        socket.connectToServer(instance_name)
        if socket.waitForConnected(500):
            socket.write(b"show")
            socket.waitForBytesWritten(500)
            return 0
        if not server.listen(instance_name):
            QMessageBox.warning(None, "Moba Quick Connect", "이미 실행 중이거나 실행 잠금이 사용 중입니다.")
            return 1
    try:
        store = core.Store(args.data_dir)
    except (OSError, ValueError) as exc:
        QMessageBox.critical(None, "Moba Quick Connect", str(exc))
        return 1
    window = MainWindow(store, dry_run=args.dry_run, no_tray=args.no_tray)
    def received():
        client = server.nextPendingConnection()
        if client:
            client.disconnectFromServer()
            client.deleteLater()
        window.show_popup()
    server.newConnection.connect(received)
    if not args.no_hotkey:
        window.hotkey = ScopedHotkey(sys.executable, store.state["moba_exe"], window)
        window.hotkey.triggered.connect(window.show_popup, Qt.ConnectionType.QueuedConnection)
        try:
            window.hotkey.start()
        except OSError as exc:
            window.set_status(str(exc), True)
    if not args.hidden or not window.tray:
        window.show()
    exit_code = app.exec()
    if window.hotkey:
        window.hotkey.stop()
    server.close()
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
