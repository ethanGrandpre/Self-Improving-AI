import json
import os
from pathlib import Path
import tempfile
import time
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
from protected.gui import Window
from protected.supervisor import Supervisor
from test_system import TrustedFixtureRunner, FixtureModel

class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.s = Supervisor(self.temp.name, TrustedFixtureRunner, FixtureModel)
        self.w = Window(self.s, autostart=False)
        self.w.show()
        self.app.processEvents()

    def tearDown(self):
        self.w.close()
        self.temp.cleanup()

    def test_fallback_controls_unavailable_metrics_and_source_navigation(self):
        self.assertTrue(self.w.control_buttons['Emergency stop'].isVisible())
        self.assertIn('unavailable', self.w.metrics.text())
        self.assertEqual(self.w.version.currentText(), 'initial')
        self.assertIn('def handle', self.w.after.toPlainText())
        self.w.control_buttons['Emergency stop'].click()
        self.assertTrue(self.s.store.get('emergency_latched'))

    def test_experiment_data_populates_history_diff_and_memory(self):
        self.s.cycle()
        self.w.refresh()
        self.app.processEvents()
        self.assertEqual(self.w.history.rowCount(), 1)
        self.w.history.selectRow(0)
        self.app.processEvents()
        self.assertIn('accuracy', self.w.detail.toPlainText())
        self.assertIn('Deterministic lifecycle fixture', self.w.diff.toPlainText())
        self.assertTrue(self.w.memory.toPlainText())
        self.assertEqual(len(self.w.plot.rows), 1)
        for index in range(self.w.metric_selector.count()):
            self.w.metric_selector.setCurrentIndex(index)
            self.app.processEvents()
            self.assertFalse(self.w.plot.grab().isNull())

if __name__ == '__main__':
    unittest.main()
