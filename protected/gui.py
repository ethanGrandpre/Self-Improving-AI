"""Protected native shell. Editable layout is declarative and rendered inside this shell."""
import datetime
import difflib
import json
from pathlib import Path
import re
import threading
import time

import psutil
from PySide6.QtCore import Qt, QTimer, QRectF
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QTabWidget, QPlainTextEdit, QTableWidget, QTableWidgetItem,
    QHeaderView, QSplitter, QComboBox, QDialog, QDialogButtonBox, QMessageBox, QLineEdit)

from .inference import hardware

STYLE = '''
QWidget { background: #10151e; color: #dce5ee; font: 13px 'Inter', '.AppleSystemUIFont', 'Sans Serif'; }
QMainWindow { background: #10151e; }
QLabel#title { font-size: 27px; font-weight: 650; color: #f4f8fc; }
QLabel#muted { color: #8b9cae; }
QLabel#stat { background: #1a2330; border-radius: 9px; padding: 15px; font-size: 14px; }
QPushButton { background: #253345; border: 1px solid #35465c; border-radius: 6px; padding: 8px 13px; }
QPushButton:hover { background: #34465e; }
QPushButton#primary { background: #72dcc4; color: #10231f; font-weight: 650; border: 0; }
QPushButton#emergency { background: #632b39; color: #ffced8; border: 1px solid #a64e63; font-weight: 650; }
QTabWidget::pane { border: 1px solid #293647; border-radius: 5px; }
QTabBar::tab { padding: 12px 20px; background: #18212d; color: #95a6b8; }
QTabBar::tab:selected { color: #72dcc4; background: #243142; }
QPlainTextEdit, QTableWidget, QComboBox, QLineEdit { background: #151e2a; border: 1px solid #2b3a4d; padding: 6px; }
QHeaderView::section { background: #223043; padding: 8px; border: 0; color: #aabbd0; }
QTableWidget { gridline-color: #243144; selection-background-color: #294c52; }
'''

class PythonHighlight(QSyntaxHighlighter):
    def highlightBlock(self, text):
        for pattern, color in [(r'\b(def|class|return|if|else|elif|for|while|try|except|import|from|with|raise|in|not|and|or|True|False|None)\b', '#ad9bed'),
                               (r'\b\d+\b', '#efbb81'), (r'"[^"\n]*"|\x27[^\x27\n]*\x27', '#8bceab'),
                               (r'#.*$', '#75859c')]:
            style = QTextCharFormat()
            style.setForeground(QColor(color))
            for match in re.finditer(pattern, text):
                self.setFormat(match.start(), match.end()-match.start(), style)

class HistoryPlot(QWidget):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.metric_key = 'accuracy'
        self.setMinimumHeight(210)
        self.setToolTip('Every point comes from a stored candidate benchmark, including rejected candidates. Timing is noisy.')

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), QColor('#151e2a'))
        painter.setPen(QColor('#95a6b8'))
        labels = {'accuracy': 'SOFTWARE CORRECTNESS', 'median_seconds': 'WALL TIME (SECONDS)',
                  'peak_rss_bytes': 'SAMPLED PEAK RSS (MB)', 'math': 'MATH HELPER',
                  'planning': 'PLANNING HELPER', 'memory': 'MEMORY RETRIEVAL',
                  'coding': 'CODING HELPER', 'debugging': 'SYNTAX DIAGNOSTICS',
                  'tool': 'PATH TOOL RELIABILITY', 'recovery': 'JSON ERROR RECOVERY',
                  'model_reasoning_accuracy': 'MODEL REASONING', 'model_coding_accuracy': 'MODEL CODING'}
        painter.drawText(18, 26, labels[self.metric_key]+' · ACTUAL CANDIDATES')
        points = [(r, r['payload'].get('candidate')) for r in reversed(self.rows)]
        points = [(r, c) for r, c in points if c]
        def value(candidate):
            result = candidate.get(self.metric_key, candidate.get('scores', {}).get(self.metric_key))
            if self.metric_key == 'peak_rss_bytes' and result is not None:
                result /= 1024**2
            return result
        points = [(r, c) for r, c in points if value(c) is not None]
        if not points:
            painter.drawText(18, 75, 'Unavailable — no candidate benchmarks recorded')
            return
        left, top, width, height = 55, 50, self.width()-85, self.height()-90
        fraction = self.metric_key not in ('median_seconds', 'peak_rss_bytes')
        maximum = 1 if fraction else max(value(c) for _, c in points)*1.2
        maximum = maximum or 1
        painter.setPen(QColor('#2b3c50'))
        for tick in [0, .25, .5, .75, 1]:
            y = top + (1-tick)*height
            painter.drawLine(left, int(y), left+width, int(y))
            painter.drawText(7, int(y)+4, f'{tick:.0%}' if fraction else f'{tick*maximum:.2f}')
        previous = None
        for index, (row, candidate) in enumerate(points):
            x = left + index*width/max(1, len(points)-1)
            y = top + (1-value(candidate)/maximum)*height
            if previous:
                painter.setPen(QPen(QColor('#5e7e93'), 1))
                painter.drawLine(int(previous[0]), int(previous[1]), int(x), int(y))
            color = '#72dcc4' if row['status'] == 'accepted' else '#eb9c95'
            painter.setPen(QPen(QColor(color), 2))
            painter.setBrush(QColor(color))
            painter.drawEllipse(QRectF(x-4, y-4, 8, 8))
            previous = (x, y)
        painter.setPen(QColor('#95a6b8'))
        painter.drawText(left, self.height()-13, 'Oldest experiment')
        painter.drawText(max(left, self.width()-160), self.height()-13, 'Latest experiment')

def editor(text=''):
    box = QPlainTextEdit()
    box.setReadOnly(True)
    box.setFont(QFont('Menlo', 11))
    box.setPlainText(text)
    return box

class Window(QMainWindow):
    def __init__(self, supervisor, autostart=True):
        super().__init__()
        self.s = supervisor
        self.last_event = None
        self.rows = []
        self.layout_version = None
        self.setWindowTitle('Recursive Lab · Local AI')
        self.resize(1280, 860)
        self.setMinimumSize(960, 680)
        self.setStyleSheet(STYLE)
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(25, 20, 25, 20)
        layout.setSpacing(15)
        header = QHBoxLayout()
        brand = QVBoxLayout()
        self.title = QLabel('Recursive Lab')
        self.title.setTextFormat(Qt.PlainText)
        self.title.setObjectName('title')
        self.subtitle = QLabel('LOCAL SOFTWARE EVOLUTION  /  PROTECTED SUPERVISION')
        self.subtitle.setObjectName('muted')
        brand.addWidget(self.title)
        brand.addWidget(self.subtitle)
        header.addLayout(brand)
        header.addStretch()
        self.status = QLabel('READY')
        header.addWidget(self.status)
        layout.addLayout(header)

        controls = QHBoxLayout()
        actions = [('Start', self.s.start, 'primary'), ('Pause', self.s.pause, ''),
                   ('Resume', self.s.resume, ''), ('Stop', self.s.stop, ''),
                   ('Run benchmark', self.run_benchmark, ''), ('Settings', self.settings, ''),
                   ('Emergency stop', lambda: self.s.stop(emergency=True), 'emergency')]
        self.control_buttons = {}
        for title, callback, name in actions:
            button = QPushButton(title)
            button.setObjectName(name)
            button.setAccessibleName(title)
            button.clicked.connect(callback)
            controls.addWidget(button)
            self.control_buttons[title] = button
        layout.addLayout(controls)

        stats = QHBoxLayout()
        self.stat_boxes = []
        for _ in range(4):
            label = QLabel('—')
            label.setObjectName('stat')
            stats.addWidget(label)
            self.stat_boxes.append(label)
        layout.addLayout(stats)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)

        dashboard = QWidget()
        self.dashboard_layout = QVBoxLayout(dashboard)
        self.objective = QLabel('Establish baseline and inspect source')
        self.objective.setTextFormat(Qt.PlainText)
        self.objective.setWordWrap(True)
        self.objective.setObjectName('stat')
        self.metrics = QLabel('Measurements unavailable until a benchmark has run.')
        self.metrics.setWordWrap(True)
        self.plot = HistoryPlot()
        self.metric_selector = QComboBox()
        metric_labels = [('accuracy', 'Software task completion'), ('median_seconds', 'Execution latency'),
                         ('peak_rss_bytes', 'Sampled memory consumption'), ('math', 'Math helper correctness'),
                         ('planning', 'Planning helper correctness'), ('memory', 'Memory retrieval correctness'),
                         ('coding', 'Coding helper correctness'), ('debugging', 'Debugging helper correctness'),
                         ('tool', 'Tool reliability'), ('recovery', 'Error recovery'),
                         ('model_reasoning_accuracy', 'Model reasoning — unavailable'),
                         ('model_coding_accuracy', 'Model coding — unavailable')]
        for key, label in metric_labels:
            self.metric_selector.addItem(label, key)
        self.metric_selector.currentIndexChanged.connect(self.select_metric)
        graph = QWidget()
        graph_layout = QVBoxLayout(graph)
        graph_layout.setContentsMargins(0, 0, 0, 0)
        graph_layout.addWidget(self.metric_selector)
        graph_layout.addWidget(self.plot)
        note = QLabel('Each experiment uses a fresh randomized corpus. Inspect paired results and uncertainty before inferring a trend.')
        note.setObjectName('muted')
        note.setWordWrap(True)
        graph_layout.addWidget(note)
        self.activity = QLabel('Ready')
        self.activity.setTextFormat(Qt.PlainText)
        self.activity.setWordWrap(True)
        self.panels = {'objective': self.objective, 'metrics': self.metrics,
                       'history': graph, 'activity': self.activity}
        for widget in self.panels.values():
            self.dashboard_layout.addWidget(widget)
        self.dashboard_layout.addStretch()
        self.tabs.addTab(dashboard, 'Overview')

        experiments = QWidget()
        exp_layout = QVBoxLayout(experiments)
        self.history = QTableWidget(0, 5)
        self.history.setHorizontalHeaderLabels(['Generation / parent', 'Decision', 'Objective', 'Accuracy', 'Latency'])
        self.history.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.history.setSelectionBehavior(QTableWidget.SelectRows)
        self.history.setEditTriggers(QTableWidget.NoEditTriggers)
        self.history.itemSelectionChanged.connect(self.select_experiment)
        exp_layout.addWidget(self.history, 1)
        self.detail = editor()
        exp_layout.addWidget(self.detail, 1)
        self.tabs.addTab(experiments, 'Evolution & experiments')

        source = QWidget()
        source_layout = QVBoxLayout(source)
        source_controls = QHBoxLayout()
        self.version = QComboBox()
        self.file = QComboBox()
        self.version.currentTextChanged.connect(self.source_files)
        self.file.currentTextChanged.connect(self.show_source)
        restore = QPushButton('Restore selected stable version')
        restore.clicked.connect(self.restore)
        source_controls.addWidget(self.version)
        source_controls.addWidget(self.file, 1)
        source_controls.addWidget(restore)
        source_layout.addLayout(source_controls)
        split = QSplitter()
        self.before, self.after = editor(), editor()
        self.highlighters = [PythonHighlight(self.before.document()), PythonHighlight(self.after.document())]
        split.addWidget(self.before)
        split.addWidget(self.after)
        source_layout.addWidget(QLabel('Parent source                                                 Selected version source'))
        source_layout.addWidget(split)
        self.diff = editor()
        source_layout.addWidget(self.diff)
        self.tabs.addTab(source, 'Source & differences')

        memory_panel = QWidget()
        memory_layout = QVBoxLayout(memory_panel)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Search persistent memory…')
        self.search.textChanged.connect(self.show_memory)
        memory_layout.addWidget(self.search)
        self.memory = editor()
        memory_layout.addWidget(self.memory)
        self.tabs.addTab(memory_panel, 'Memory')
        self.feed = editor()
        self.tabs.addTab(self.feed, 'Live activity')
        self.footer = QLabel('Protected controls remain available if editable application code fails.')
        self.footer.setObjectName('muted')
        layout.addWidget(self.footer)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(1000)
        self.refresh()
        if autostart:
            QTimer.singleShot(100, self.s.start)

    def select_metric(self, *_):
        self.plot.metric_key = self.metric_selector.currentData()
        self.plot.update()

    def refresh(self):
        s = self.s
        events = s.store.events()
        newest = events[0]['id'] if events else 0
        running = s.thread and s.thread.is_alive() and not s.stopped.is_set()
        status = 'EMERGENCY STOPPED' if s.store.get('emergency_latched', False) else (
            'PAUSED' if s.paused.is_set() else ('RUNNING' if running else 'STOPPED'))
        self.status.setText(status)
        rows = s.store.experiments()
        accepted = sum(r['status'] == 'accepted' for r in rows)
        rejected = sum(r['status'] in ('failed', 'rejected') for r in rows)
        regressions = sum(bool(r['payload'].get('regressions')) for r in rows)
        ram = psutil.virtual_memory()
        self.stat_boxes[0].setText(f'ACTIVE VERSION\n{s.state["active"]}\n{accepted} accepted · {rejected} rejected / failed')
        self.stat_boxes[1].setText(f'EXPERIMENTS\n{len(rows)} recorded · {regressions} regressions\nLatest {len(rows)} entries shown')
        self.stat_boxes[2].setText(f'HOST RESOURCES\nCPU {psutil.cpu_percent():.0f}% · RAM {ram.percent:.0f}%\n{s.disk_usage()/1024**2:.1f} MB local data')
        self.stat_boxes[3].setText(f'LOCAL MODEL\n{s.config["model"]}\nUptime {int(time.time()-s.started)} seconds')
        self.objective.setText('CURRENT OBJECTIVE\n' + s.objective)
        self.activity.setText(f'{s.agent}  ·  {s.activity[:600]}')
        benchmark = s.store.get('latest_benchmark')
        if benchmark:
            scores = '  ·  '.join(f'{k} {v:.0%}' for k, v in benchmark['scores'].items())
            self.metrics.setText(f"SOFTWARE CONTRACT BENCHMARKS\n{scores}\n"
                f"Latency {benchmark['median_seconds']:.3f}s ± sample SD {benchmark['timing_stdev'] or 0:.3f}s · "
                f"sampled peak RSS {benchmark['peak_rss_bytes']/1024**2:.1f} MB\n"
                'Model reasoning / coding accuracy: unavailable. Helper tests do not measure model intelligence.')
        if newest != self.last_event:
            self.last_event = newest
            self.rows = rows
            self.plot.rows = rows
            self.plot.update()
            self.history.setRowCount(len(rows))
            for i, row in enumerate(rows):
                c = row['payload'].get('candidate', {})
                values = [row['id']+' ← '+str(row['parent']), row['status'], row['objective'],
                          f'{c["accuracy"]:.1%}' if c else 'Unavailable',
                          f'{c["median_seconds"]:.3f}s' if c else 'Unavailable']
                for j, value in enumerate(values):
                    self.history.setItem(i, j, QTableWidgetItem(value))
            self.feed.setPlainText('\n\n'.join(datetime.datetime.fromtimestamp(e['at']).astimezone().isoformat(timespec='seconds')
                + f'  [{e["kind"]}]  {e["message"]}' for e in events))
            chosen = self.version.currentText()
            versions = ['initial'] + [r['id'] for r in reversed(rows) if (s.versions/r['id']).exists()]
            self.version.blockSignals(True)
            self.version.clear()
            self.version.addItems(versions)
            self.version.setCurrentText(chosen if chosen in versions else s.state['active'])
            self.version.blockSignals(False)
            self.source_files()
            self.show_memory()
        if self.layout_version != s.state['active']:
            self.layout_version = s.state['active']
            threading.Thread(target=self.load_layout, daemon=True).start()
        pending = getattr(self, 'pending_layout', None)
        if pending:
            self.pending_layout = None
            self.title.setText(pending.get('title', 'Recursive Lab')[:80])
            for widget in self.panels.values():
                self.dashboard_layout.removeWidget(widget)
            for index, panel in enumerate(pending['panels']):
                self.dashboard_layout.insertWidget(index, self.panels[panel])

    def load_layout(self):
        try:
            spec, _ = self.s.runner.run(self.s.source, {'action': 'dashboard'})
            if (isinstance(spec, dict) and isinstance(spec.get('title'), str)
                and isinstance(spec.get('panels'), list) and len(spec['panels']) == 4
                and set(spec['panels']) == set(self.panels)):
                self.pending_layout = spec
        except Exception as exc:
            self.s.store.event('fallback_ui', f'Protected interface active: {exc}')

    def select_experiment(self):
        index = self.history.currentRow()
        if 0 <= index < len(self.rows):
            self.detail.setPlainText(json.dumps(self.rows[index], indent=2, ensure_ascii=False))
            self.version.setCurrentText(self.rows[index]['id'])

    def source_files(self, *_):
        directory = self.s.versions/self.version.currentText()
        chosen = self.file.currentText()
        files = [str(p.relative_to(directory)) for p in sorted(directory.rglob('*.py'))]
        self.file.blockSignals(True)
        self.file.clear()
        self.file.addItems(files)
        if chosen in files:
            self.file.setCurrentText(chosen)
        self.file.blockSignals(False)
        self.show_source()

    def show_source(self, *_):
        identifier, name = self.version.currentText(), self.file.currentText()
        if not identifier or not name:
            return
        path = self.s.versions/identifier/name
        selected = path.read_text() if path.exists() else ''
        parent_id = next((r['parent'] for r in self.rows if r['id'] == identifier), None)
        parent = self.s.versions/str(parent_id)/name
        old = parent.read_text() if parent.exists() else ''
        self.before.setPlainText(old)
        self.after.setPlainText(selected)
        self.diff.setPlainText(''.join(difflib.unified_diff(old.splitlines(True), selected.splitlines(True),
                                                         fromfile='parent/'+name, tofile=identifier+'/'+name)))

    def show_memory(self, *_):
        self.memory.setPlainText(json.dumps(self.s.store.memories(self.search.text()), indent=2, ensure_ascii=False))

    def restore(self):
        try:
            self.s.restore(self.version.currentText())
        except Exception as exc:
            QMessageBox.warning(self, 'Restore unavailable', str(exc))

    def run_benchmark(self):
        def run():
            try:
                self.s.benchmark()
            except Exception as exc:
                self.s.emit('benchmark_error', str(exc))
        threading.Thread(target=run, daemon=True).start()

    def settings(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('Protected configuration')
        dialog.resize(690, 600)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel('Stop the engine before saving. Inference must use loopback HTTP.\n'
                               'Candidate network and external directory grants are disabled in this release.'))
        box = QPlainTextEdit(json.dumps(self.s.config, indent=2))
        layout.addWidget(box)
        clear = QPushButton('Clear emergency stop latch')
        clear.clicked.connect(lambda: self.s.store.set('emergency_latched', False))
        layout.addWidget(clear)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.Accepted:
            try:
                self.s.save_config(json.loads(box.toPlainText()))
            except Exception as exc:
                QMessageBox.warning(self, 'Configuration rejected', str(exc))

    def closeEvent(self, event):
        self.s.close()
        event.accept()

def launch(supervisor, autostart=True):
    app = QApplication.instance() or QApplication([])
    app.setApplicationName('Recursive Lab')
    window = Window(supervisor, autostart)
    window.show()
    return app.exec()
