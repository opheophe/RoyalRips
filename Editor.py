import sys
import os
import re
import traceback
import configparser
from pathlib import Path
from datetime import datetime
from PyQt6.QtWidgets import (QApplication, QMainWindow, QSplitter, QTextEdit,
                             QToolBar, QMessageBox)
from PyQt6.QtCore import Qt, QRegularExpression, QPoint, QEvent, QUrl
from PyQt6.QtGui import QSyntaxHighlighter, QTextCharFormat, QFont, QKeySequence, QShortcut, QPalette, QColor
from PyQt6.QtWebEngineWidgets import QWebEngineView

if getattr(sys, 'frozen', False):
    _EDITOR_BASE = Path(os.path.dirname(sys.executable))
else:
    _EDITOR_BASE = Path(__file__).parent

SETTINGS_FILE_PATH = _EDITOR_BASE / "Editor.ini"
LOGS_DIR = _EDITOR_BASE / "logs"
LOG_KEEP = 10

def _exception_logger(exc_type, exc_value, exc_tb):
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    log_path = LOGS_DIR / f"crash_{now.strftime('%Y-%m-%d %H%M%S')}.txt"
    try:
        with open(log_path, "w", encoding="utf-8") as f:
            traceback.print_exception(exc_type, exc_value, exc_tb, file=f)
    except Exception:
        pass
    old = sorted(LOGS_DIR.glob("crash_*.txt"), key=lambda p: p.stat().st_mtime, reverse=True)
    for p in old[LOG_KEEP:]:
        try:
            p.unlink()
        except Exception:
            pass
    sys.__excepthook__(exc_type, exc_value, exc_tb)

sys.excepthook = _exception_logger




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
    # Block-level tags that get a data-source-line attribute
    BLOCK_TAGS = r'(?:div|p|h[1-6]|li|section|header|article|nav|main|aside|footer|blockquote|figure|figcaption|details|summary)'

    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)

        self.code_pane = QTextEdit()
        self.code_pane.setPlaceholderText("")
        font = QFont("Courier New", 14)
        font.setStyleHint(QFont.StyleHint.Monospace)
        self.code_pane.setFont(font)
        self.code_pane.document().setDefaultFont(font)
        self.code_pane.setStyleSheet("")
        self.addWidget(self.code_pane)

        self.highlighter = HTMLHighlighter(self.code_pane.document())

        self.preview_pane = QWebEngineView()
        self.addWidget(self.preview_pane)

        self.setSizes([400, 400])

        # Mode
        self._mode = "editor"

        # Base URL for resolving relative paths (images etc.)
        self._base_url = QUrl()

        # Scroll sync state
        self._pending_sync_line = None
        self._suppress_scroll_sync = False

        # Connect signals
        self.code_pane.textChanged.connect(self._update_preview)
        self.code_pane.verticalScrollBar().valueChanged.connect(self._on_scroll_changed)
        self.preview_pane.loadFinished.connect(self._on_preview_loaded)

        self.code_pane.setPlainText("<h1>Live Preview</h1>\n<p>Type here...</p>")

    # ------------------------------------------------------------------
    # HTML preprocessing: inject data-source-line attributes
    # ------------------------------------------------------------------

    @staticmethod
    def _inject_source_lines(raw_html):
        lines = raw_html.splitlines()
        pattern = re.compile(
            r'(<' + SplitPaneHTMLEditor.BLOCK_TAGS + r'\b(?![^>]*data-source-line)[^>]*?)(\s?/?>)',
            re.IGNORECASE
        )
        out = []
        for lineno, line in enumerate(lines, 1):
            def replacer(m, _ln=lineno):
                return f'{m.group(1)} data-source-line="{_ln}"{m.group(2)}'
            line = pattern.sub(replacer, line)
            out.append(line)
        return '\n'.join(out)

    # ------------------------------------------------------------------
    # Preview rendering
    # ------------------------------------------------------------------

    def _update_preview(self):
        # Capture current top-visible line before DOM rebuild
        cursor = self.code_pane.cursorForPosition(QPoint(0, 0))
        self._pending_sync_line = cursor.blockNumber() + 1

        raw_html = self.code_pane.toPlainText()
        processed = self._inject_source_lines(raw_html)
        self.preview_pane.setHtml(processed, self._base_url)
        self._set_preview_bg()

    # ------------------------------------------------------------------
    # Scroll sync: code pane → preview pane
    # ------------------------------------------------------------------

    def _on_scroll_changed(self, value):
        if self._suppress_scroll_sync:
            return
        cursor = self.code_pane.cursorForPosition(QPoint(0, 0))
        line_no = cursor.blockNumber() + 1
        self._pending_sync_line = line_no
        self._sync_preview_to_line(line_no)

    def _sync_preview_to_line(self, line_no):
        js = (
            "(function() {"
            "  var find = function(ln) {"
            "    return document.querySelector('[data-source-line=\"' + ln + '\"]');"
            "  };"
            f"  var el = find({line_no});"
            "  if (el) { el.scrollIntoView({ behavior: 'auto', block: 'start' }); return; }"
            f"  for (var n = {line_no} - 1; n >= 0; n--) {{"
            "    el = find(n);"
            "    if (el) { el.scrollIntoView({ behavior: 'auto', block: 'start' }); return; }"
            "  }"
            "})();"
        )
        self.preview_pane.page().runJavaScript(js)

    # ------------------------------------------------------------------
    # Preview load finished → re-sync
    # ------------------------------------------------------------------

    def _on_preview_loaded(self, ok):
        if ok and self._pending_sync_line is not None:
            self._suppress_scroll_sync = True
            self._sync_preview_to_line(self._pending_sync_line)
            self._pending_sync_line = None
            self._suppress_scroll_sync = False

    # ------------------------------------------------------------------
    # System theme support
    # ------------------------------------------------------------------

    def apply_theme(self, is_dark):
        bg = QColor("#1E1E1E") if is_dark else QColor("#FFFFFF")
        fg = QColor("#D4D4D4") if is_dark else QColor("#1E1E1E")
        self.code_pane.setStyleSheet(f"""
            QTextEdit {{
                background-color: {bg.name()};
                color: {fg.name()};
            }}
        """)
        self._preview_bg = bg

    def _set_preview_bg(self):
        if hasattr(self, "_preview_bg"):
            self.preview_pane.page().setBackgroundColor(self._preview_bg)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_html(self):
        return self.code_pane.toPlainText()

    def set_html(self, text, base_url=None):
        if base_url:
            self._base_url = base_url
        self.code_pane.setPlainText(text)


# ---------------------------------------------------------------------------
# Main application window
# ---------------------------------------------------------------------------

class MainWindow(QMainWindow):
    ZOOM_MIN = -5
    ZOOM_MAX = 10

    def __init__(self, file_path=None):
        super().__init__()
        self.setWindowTitle("HTML Editor")
        self.resize(1200, 800)

        self.current_file = file_path
        self.saved_content = ""
        self.dirty = False

        self.editor = SplitPaneHTMLEditor()
        self.setCentralWidget(self.editor)

        self.current_zoom = 0

        self._setup_toolbar()
        self._setup_zoom_shortcuts()
        if self.current_file:
            self._load_file(self.current_file)
        self._load_settings()
        self._apply_system_theme()

        self.editor.code_pane.installEventFilter(self)
        self.editor.preview_pane.installEventFilter(self)

        self.editor.code_pane.textChanged.connect(self._on_text_changed)

        style_hints = QApplication.styleHints()
        if hasattr(style_hints, 'colorSchemeChanged'):
            style_hints.colorSchemeChanged.connect(self._apply_system_theme)

    # ------------------------------------------------------------------
    # Settings persistence
    # ------------------------------------------------------------------

    def _load_settings(self):
        config = configparser.ConfigParser()
        config.read_dict({"Window": {"width": "1200", "height": "800", "zoom": "0"}})
        if SETTINGS_FILE_PATH.exists():
            config.read(str(SETTINGS_FILE_PATH))
        w = int(config["Window"]["width"])
        h = int(config["Window"]["height"])
        self.resize(w, h)
        saved_zoom = int(config["Window"]["zoom"])
        if saved_zoom != 0:
            self._set_zoom(saved_zoom)

    def _save_settings(self):
        config = configparser.ConfigParser()
        config["Window"] = {
            "width": str(self.width()),
            "height": str(self.height()),
            "zoom": str(self.current_zoom),
        }
        with open(str(SETTINGS_FILE_PATH), "w") as f:
            config.write(f)

    def _apply_system_theme(self):
        style_hints = QApplication.styleHints()
        if hasattr(style_hints, 'colorScheme'):
            is_dark = style_hints.colorScheme() == Qt.ColorScheme.Dark
        else:
            bg = self.palette().color(QPalette.ColorRole.Window)
            is_dark = bg.lightness() < 128
        self.editor.apply_theme(is_dark)

    def _set_zoom(self, zoom):
        zoom = max(self.ZOOM_MIN, min(self.ZOOM_MAX, zoom))
        steps = zoom - self.current_zoom
        if steps > 0:
            self.editor.code_pane.zoomIn(steps)
        elif steps < 0:
            self.editor.code_pane.zoomOut(-steps)
        self.current_zoom = zoom
        factor = 1.0 + (self.current_zoom * 0.1)
        self.editor.preview_pane.setZoomFactor(factor)
        pct = int((factor * 100) + 0.5)
        self.zoom_label.setText(f"{pct}%")

    def _setup_toolbar(self):
        toolbar = QToolBar("Tools")
        self.addToolBar(toolbar)

        self.mode_action = toolbar.addAction("Mode: Editor")
        self.mode_action.triggered.connect(self._toggle_mode)

        save_action = toolbar.addAction("Save")
        save_action.triggered.connect(self._save_file)

        exit_action = toolbar.addAction("Exit")
        exit_action.triggered.connect(self._exit_app)

        toolbar.addSeparator()

        zoom_out_action = toolbar.addAction("Zoom Out")
        zoom_out_action.triggered.connect(lambda: self._apply_zoom_step(-1))

        self.zoom_label = toolbar.addAction("100%")
        self.zoom_label.setEnabled(False)

        zoom_in_action = toolbar.addAction("Zoom In")
        zoom_in_action.triggered.connect(lambda: self._apply_zoom_step(1))

    def _toggle_mode(self):
        if self.editor._mode == "editor":
            self.editor._mode = "viewer"
            self.editor.code_pane.hide()
            self.mode_action.setText("Mode: Viewer")
        else:
            self.editor._mode = "editor"
            self.editor.code_pane.show()
            self.mode_action.setText("Mode: Editor")

    # ------------------------------------------------------------------
    # Zoom
    # ------------------------------------------------------------------

    def _setup_zoom_shortcuts(self):
        QShortcut(QKeySequence("Ctrl++"), self).activated.connect(lambda: self._apply_zoom_step(1))
        QShortcut(QKeySequence("Ctrl+="), self).activated.connect(lambda: self._apply_zoom_step(1))
        QShortcut(QKeySequence("Ctrl+-"), self).activated.connect(lambda: self._apply_zoom_step(-1))

    def _apply_zoom_step(self, direction):
        new_zoom = self.current_zoom + (1 if direction > 0 else -1)
        if new_zoom < self.ZOOM_MIN or new_zoom > self.ZOOM_MAX:
            return
        self.current_zoom = new_zoom
        if direction > 0:
            self.editor.code_pane.zoomIn(1)
        else:
            self.editor.code_pane.zoomOut(1)
        factor = 1.0 + (self.current_zoom * 0.1)
        self.editor.preview_pane.setZoomFactor(factor)
        pct = int((factor * 100) + 0.5)
        self.zoom_label.setText(f"{pct}%")

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta > 0:
                self._apply_zoom_step(1)
            elif delta < 0:
                self._apply_zoom_step(-1)
            event.accept()
        else:
            super().wheelEvent(event)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Wheel and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta > 0:
                self._apply_zoom_step(1)
            elif delta < 0:
                self._apply_zoom_step(-1)
            event.accept()
            return True
        return super().eventFilter(obj, event)

    def _load_file(self, path):
        if path and os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                content = f.read()
            base = QUrl.fromLocalFile(str(Path(path).parent.parent) + "/")
            self.editor.set_html(content, base_url=base)
            self.saved_content = content
            self.dirty = False

    def _on_text_changed(self):
        current = self.editor.get_html()
        self.dirty = current != self.saved_content

    def _save_file(self):
        if not self.current_file:
            return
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
            self._save_settings()
            event.accept()
        else:
            event.ignore()


def main():
    # QtWebEngine sandbox doesn't work on network paths
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--no-sandbox"
    app = QApplication(sys.argv)
    file_path = None
    viewer_mode = False
    for arg in sys.argv[1:]:
        if arg == "--viewer":
            viewer_mode = True
        elif not arg.startswith("-"):
            file_path = arg
    window = MainWindow(file_path=file_path)
    if viewer_mode:
        window._toggle_mode()
    window.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
