import sys
import os
from PyQt6.QtWidgets import (QApplication, QMainWindow, QSplitter, QTextEdit,
                             QToolBar, QMessageBox)
from PyQt6.QtCore import Qt, QRegularExpression
from PyQt6.QtGui import QSyntaxHighlighter, QTextCharFormat, QFont
from PyQt6.QtWebEngineWidgets import QWebEngineView

DEFAULT_FILE = r"C:\Users\opheo\Documents\GitHub\RoyalRips\Books\132341d46d58\chapters\www.royalroad.com_fiction_127449_eldritch-horror-no-im-a-doctor_chapter_2489376_chapter-1-doctor-hector.html"


# ---------------------------------------------------------------------------
# HTML Syntax Highlighter
# ---------------------------------------------------------------------------

class HTMLHighlighter(QSyntaxHighlighter):
    def __init__(self, parent=None):
        super().__init__(parent)

        self._rules = []

        # --- 1. HTML Entities (lowest priority, applied first) ---
        entity_fmt = QTextCharFormat()
        entity_fmt.setForeground(self._color("#C586C0"))
        entity_re = QRegularExpression(r"(&[a-zA-Z]+;|&#\d+;|&#x[\da-fA-F]+;)")
        self._rules.append((entity_re, entity_fmt))

        # --- 2. Attribute values (double and single quoted strings) ---
        attr_val_fmt = QTextCharFormat()
        attr_val_fmt.setForeground(self._color("#CE9178"))
        dq_re = QRegularExpression(r'"[^"]*"')
        sq_re = QRegularExpression(r"'[^']*'")
        self._rules.append((dq_re, attr_val_fmt))
        self._rules.append((sq_re, attr_val_fmt))

        # --- 3. Attribute names (word followed by =) ---
        attr_fmt = QTextCharFormat()
        attr_fmt.setForeground(self._color("#9CDCFE"))
        attr_re = QRegularExpression(r"[\w-]+(?=\s*=)")
        self._rules.append((attr_re, attr_fmt))

        # --- 4. Tag names (word after < or </) ---
        tag_fmt = QTextCharFormat()
        tag_fmt.setForeground(self._color("#569CD6"))
        tag_fmt.setFontWeight(QFont.Weight.Bold)
        tag_name_re = QRegularExpression(r"(?<=</?)[\w-]+")
        self._rules.append((tag_name_re, tag_fmt))

        # --- 5. Tag brackets (<, >, </, />) ---
        bracket_re = QRegularExpression(r"</?(?![?!])|/?>")
        self._rules.append((bracket_re, tag_fmt))

        # --- Comment format (highest priority, applied last) ---
        self.comment_fmt = QTextCharFormat()
        self.comment_fmt.setForeground(self._color("#6A9955"))
        self.comment_fmt.setFontItalic(True)

        self.comment_single_re = QRegularExpression(r"<!--.*?-->")

    @staticmethod
    def _color(hex_str):
        from PyQt6.QtGui import QColor
        return QColor(hex_str)

    def highlightBlock(self, text):
        # Apply non-comment rules (lower priority)
        for pattern, fmt in self._rules:
            it = pattern.globalMatch(text)
            while it.hasNext():
                m = it.next()
                self.setFormat(m.capturedStart(), m.capturedLength(), fmt)

        # Apply comments (highest priority — overwrites everything)
        self._apply_comments(text)

    def _apply_comments(self, text):
        n = len(text)
        start_index = 0

        # If we are continuing a multi-line comment from a previous block
        if self.previousBlockState() == 1:
            end_index = text.find("-->")
            if end_index == -1:
                self.setFormat(0, n, self.comment_fmt)
                self.setCurrentBlockState(1)
                return
            else:
                length = end_index + 3
                self.setFormat(0, length, self.comment_fmt)
                start_index = length

        # Search for new comment blocks in the remainder of the line
        while True:
            cs = text.find("<!--", start_index)
            if cs == -1:
                break
            ce = text.find("-->", cs)
            if ce == -1:
                self.setFormat(cs, n - cs, self.comment_fmt)
                self.setCurrentBlockState(1)
                break
            else:
                length = ce + 3 - cs
                self.setFormat(cs, length, self.comment_fmt)
                start_index = ce + 3


# ---------------------------------------------------------------------------
# Reusable split-pane editor widget
# ---------------------------------------------------------------------------

class SplitPaneHTMLEditor(QSplitter):
    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)

        self.code_pane = QTextEdit()
        self.code_pane.setPlaceholderText("")
        self.code_pane.setStyleSheet("""
            QTextEdit {
                font-family: 'Courier New', monospace;
                font-size: 14px;
                background-color: #1E1E1E;
                color: #D4D4D4;
            }
        """)
        self.addWidget(self.code_pane)

        self.highlighter = HTMLHighlighter(self.code_pane.document())

        self.preview_pane = QWebEngineView()
        self.addWidget(self.preview_pane)

        self.setSizes([400, 400])

        self.code_pane.textChanged.connect(self._update_preview)

        self.code_pane.setPlainText("<h1>Live Preview</h1>\n<p>Type here...</p>")

    def _update_preview(self):
        raw_html = self.code_pane.toPlainText()
        self.preview_pane.setHtml(raw_html)

    def get_html(self):
        return self.code_pane.toPlainText()

    def set_html(self, text):
        self.code_pane.setPlainText(text)


# ---------------------------------------------------------------------------
# Main application window
# ---------------------------------------------------------------------------

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("HTML Editor")
        self.resize(1200, 800)

        self.current_file = DEFAULT_FILE
        self.saved_content = ""
        self.dirty = False

        self.editor = SplitPaneHTMLEditor()
        self.setCentralWidget(self.editor)

        self._setup_toolbar()
        self._load_file(self.current_file)

        self.editor.code_pane.textChanged.connect(self._on_text_changed)

    def _setup_toolbar(self):
        toolbar = QToolBar("Tools")
        self.addToolBar(toolbar)

        save_action = toolbar.addAction("Save")
        save_action.triggered.connect(self._save_file)

        exit_action = toolbar.addAction("Exit")
        exit_action.triggered.connect(self._exit_app)

    def _load_file(self, path):
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                content = f.read()
            self.editor.set_html(content)
            self.saved_content = content
            self.dirty = False
        else:
            self.editor.set_html("")
            self.saved_content = ""
            self.dirty = False

    def _on_text_changed(self):
        current = self.editor.get_html()
        self.dirty = current != self.saved_content

    def _save_file(self):
        with open(self.current_file, "w", encoding="utf-8") as f:
            f.write(self.editor.get_html())
        self.saved_content = self.editor.get_html()
        self.dirty = False

    def _confirm_exit(self):
        if not self.dirty:
            return True
        msg = QMessageBox(self)
        msg.setWindowTitle("Unsaved Changes")
        msg.setText("You have unsaved changes. What would you like to do?")
        save_btn = msg.addButton("Save && Exit", QMessageBox.ButtonRole.AcceptRole)
        discard_btn = msg.addButton("Exit Without Saving", QMessageBox.ButtonRole.DestructiveRole)
        cancel_btn = msg.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        msg.exec()

        if msg.clickedButton() == save_btn:
            self._save_file()
            return True
        elif msg.clickedButton() == discard_btn:
            return True
        return False

    def _exit_app(self):
        if self._confirm_exit():
            QApplication.quit()

    def closeEvent(self, event):
        if self._confirm_exit():
            event.accept()
        else:
            event.ignore()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())
