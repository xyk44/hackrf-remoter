"""Satır numaralı ve Python sözdizimi renklendirmeli kod editörü."""

from __future__ import annotations

import keyword
import re
from typing import List, Tuple

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QKeyEvent,
    QPainter,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextCursor,
    QTextFormat,
)
from PySide6.QtWidgets import QPlainTextEdit, QTextEdit, QWidget


def _fmt(color: str, bold: bool = False, italic: bool = False) -> QTextCharFormat:
    tf = QTextCharFormat()
    tf.setForeground(QColor(color))
    if bold:
        tf.setFontWeight(QFont.Weight.Bold)
    if italic:
        tf.setFontItalic(True)
    return tf


class PythonHighlighter(QSyntaxHighlighter):
    """Koyu tema uyumlu hafif Python sözdizimi renklendirici."""

    def __init__(self, document) -> None:
        super().__init__(document)
        self.rules: List[Tuple[re.Pattern, QTextCharFormat]] = []

        kw_fmt = _fmt("#c084fc", bold=True)
        builtin_fmt = _fmt("#38bdf8")
        rf_fmt = _fmt("#fbbf24", bold=True)
        def_fmt = _fmt("#60a5fa", bold=True)
        num_fmt = _fmt("#f472b6")
        str_fmt = _fmt("#4ade80")
        comment_fmt = _fmt("#64748b", italic=True)
        deco_fmt = _fmt("#fb923c")

        for kw in keyword.kwlist:
            self.rules.append((re.compile(rf"\b{re.escape(kw)}\b"), kw_fmt))

        builtins = (
            "print", "len", "range", "int", "float", "str", "list", "dict", "set",
            "tuple", "bool", "enumerate", "zip", "min", "max", "sum", "abs", "round",
            "open", "sorted", "reversed", "any", "all", "type", "isinstance", "np", "math", "time",
        )
        for bi in builtins:
            self.rules.append((re.compile(rf"\b{bi}\b"), builtin_fmt))

        self.rules.append((re.compile(r"\brf\b"), rf_fmt))
        self.rules.append((re.compile(r"\b(?:def|class)\s+([A-Za-z_][A-Za-z0-9_]*)"), def_fmt))
        self.rules.append((re.compile(r"@\w+"), deco_fmt))
        self.rules.append((re.compile(r"\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b"), num_fmt))
        self.rules.append((re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*"'), str_fmt))
        self.rules.append((re.compile(r"'[^'\\]*(?:\\.[^'\\]*)*'"), str_fmt))
        self.rules.append((re.compile(r"#[^\n]*"), comment_fmt))

        self.triple_double = re.compile(r'"""')
        self.triple_single = re.compile(r"'''")
        self.str_fmt = str_fmt

    def highlightBlock(self, text: str) -> None:
        for pattern, fmt in self.rules:
            for match in pattern.finditer(text):
                if pattern.groups:
                    start, end = match.span(1)
                else:
                    start, end = match.span()
                self.setFormat(start, end - start, fmt)

        self.setCurrentBlockState(0)
        in_multiline = self._match_multiline(text, self.triple_double, 1)
        if not in_multiline:
            self._match_multiline(text, self.triple_single, 2)

    def _match_multiline(self, text: str, delimiter: re.Pattern, in_state: int) -> bool:
        if self.previousBlockState() == in_state:
            start = 0
            add = 0
        else:
            m = delimiter.search(text)
            if not m:
                return False
            start = m.start()
            add = m.end() - m.start()

        while start >= 0:
            end_m = delimiter.search(text, start + add)
            if end_m:
                end = end_m.end()
                length = end - start
                self.setCurrentBlockState(0)
                self.setFormat(start, length, self.str_fmt)
                next_m = delimiter.search(text, end)
                if next_m:
                    start = next_m.start()
                    add = next_m.end() - next_m.start()
                else:
                    break
            else:
                self.setCurrentBlockState(in_state)
                self.setFormat(start, len(text) - start, self.str_fmt)
                break
        return self.currentBlockState() == in_state


class _LineNumberArea(QWidget):
    def __init__(self, editor: "CodeEditor") -> None:
        super().__init__(editor)
        self._editor = editor

    def sizeHint(self) -> QSize:
        return QSize(self._editor.line_number_area_width(), 0)

    def paintEvent(self, event) -> None:
        self._editor.line_number_area_paint_event(event)


class CodeEditor(QPlainTextEdit):
    """Satır numaralı, otomatik girintili Python kod editörü."""

    run_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        font = QFont("JetBrains Mono")
        font.setStyleHint(QFont.StyleHint.Monospace)
        font.setFamilies(["JetBrains Mono", "Fira Code", "DejaVu Sans Mono", "Consolas", "monospace"])
        font.setPointSize(10)
        self.setFont(font)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * 4)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)

        self._line_number_area = _LineNumberArea(self)
        self.highlighter = PythonHighlighter(self.document())

        self.blockCountChanged.connect(self._update_line_number_area_width)
        self.updateRequest.connect(self._update_line_number_area)
        self.cursorPositionChanged.connect(self._highlight_current_line)

        self._update_line_number_area_width(0)
        self._highlight_current_line()

    def line_number_area_width(self) -> int:
        digits = max(3, len(str(max(1, self.blockCount()))))
        return 12 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_line_number_area_width(self, _new_count: int) -> None:
        self.setViewportMargins(self.line_number_area_width(), 0, 0, 0)

    def _update_line_number_area(self, rect: QRect, dy: int) -> None:
        if dy:
            self._line_number_area.scroll(0, dy)
        else:
            self._line_number_area.update(0, rect.y(), self._line_number_area.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_line_number_area_width(0)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        cr = self.contentsRect()
        self._line_number_area.setGeometry(QRect(cr.left(), cr.top(), self.line_number_area_width(), cr.height()))

    def line_number_area_paint_event(self, event) -> None:
        painter = QPainter(self._line_number_area)
        painter.fillRect(event.rect(), QColor("#0e131a"))

        block = self.firstVisibleBlock()
        block_number = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())
        cur_block = self.textCursor().blockNumber()

        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                number = str(block_number + 1)
                painter.setPen(QColor("#38bdf8") if block_number == cur_block else QColor("#53657a"))
                painter.drawText(
                    0,
                    top,
                    self._line_number_area.width() - 6,
                    self.fontMetrics().height(),
                    Qt.AlignmentFlag.AlignRight,
                    number,
                )
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            block_number += 1

    def _highlight_current_line(self) -> None:
        selections = []
        if not self.isReadOnly():
            sel = QTextEdit.ExtraSelection()
            sel.format.setBackground(QColor("#18212d"))
            sel.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
            sel.cursor = self.textCursor()
            sel.cursor.clearSelection()
            selections.append(sel)
        self.setExtraSelections(selections)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        # F5 veya Ctrl+Enter -> çalıştır
        if event.key() == Qt.Key.Key_F5 or (
            event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and (event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        ):
            self.run_requested.emit()
            return

        # Tab -> 4 boşluk
        if event.key() == Qt.Key.Key_Tab and not (event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self.insertPlainText("    ")
            return

        # Enter -> otomatik girinti
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            cursor = self.textCursor()
            line_text = cursor.block().text()
            indent = line_text[: len(line_text) - len(line_text.lstrip(" "))]
            if line_text.rstrip().endswith(":"):
                indent += "    "
            super().keyPressEvent(event)
            self.insertPlainText(indent)
            return

        super().keyPressEvent(event)

    def insert_snippet(self, snippet: str) -> None:
        """İmlecin bulunduğu konuma kod parçası ekler."""
        cursor = self.textCursor()
        cursor.insertText(snippet)
        self.setTextCursor(cursor)
        self.setFocus()
