"""本地无应用签名版的入口、运行身份与真实窗口回归。"""
from __future__ import annotations

import io
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


class LocalNoSignEntryTests(unittest.TestCase):
    def test_removed_update_commands_fail_before_gui_or_worker_imports(self):
        import main

        for flag in ('--update-fetch-worker', '--update-health', '--update-check', '--update-public-check'):
            for argument in (flag, flag + '=unused'):
                with self.subTest(argument=argument), patch.object(main.sys, 'argv', ['MediaFlow.exe', argument]), \
                        patch.object(main.sys, 'stderr', io.StringIO()) as stderr, \
                        patch('builtins.__import__', side_effect=AssertionError('不应导入GUI或更新模块')):
                    self.assertEqual(main.main(), 2)
                    self.assertIn('本地回退版', stderr.getvalue())

    def test_build_info_entry_remains_available_without_gui(self):
        import main
        from utils.build_info import runtime_identity

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'identity.json'
            with patch.object(main.sys, 'argv', ['MediaFlow.exe', '--build-info', str(output)]):
                self.assertEqual(main.main(), 0)
            import json
            report = json.loads(output.read_text(encoding='utf-8'))
            self.assertTrue(report['local_only'])
            self.assertFalse(report['application_signing_enabled'])
            self.assertFalse(report['update_module_loaded'])
            self.assertEqual(report['update_feature_revision'], 0)
            self.assertEqual(report['app_version'], runtime_identity()['app_version'])


class LocalNoSignIdentityTests(unittest.TestCase):
    def test_runtime_identity_has_no_updater_or_release_trust_metadata(self):
        from utils import build_info

        build_info.runtime_identity.cache_clear()
        original_import = build_info.importlib.import_module
        with patch.object(build_info.importlib, 'import_module', wraps=original_import) as imported:
            report = build_info.runtime_identity()
        self.assertFalse(any(call.args[0].startswith('core.update_') for call in imported.call_args_list))
        self.assertTrue(report['local_only'])
        self.assertFalse(report['application_signing_enabled'])
        self.assertEqual(report['update_modules'], {})
        self.assertFalse(report['update_module_loaded'])
        self.assertEqual(report['update_feature_revision'], 0)
        self.assertNotIn('update_channel', report)
        self.assertNotIn('release_channel_state', report)
        self.assertTrue(report['dash_module_loaded'])
        self.assertTrue(report['track_module_loaded'])
        self.assertTrue(report['storage_module_loaded'])

    def test_source_identity_does_not_require_a_publisher_channel(self):
        from utils.build_info import source_digest

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ('main.py', 'MediaFlow.spec', 'native/webview2/Host.cs', 'native/recycle/Recycle.cs',
                         'core/example.py', 'ui/example.py', 'utils/example.py'):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(name, encoding='utf-8')
            expected = source_digest(root)
            self.assertEqual(len(expected), 64)
            (root / 'assets').mkdir()
            (root / 'assets/update-channel.json').write_text('{"unrelated":true}', encoding='utf-8')
            self.assertEqual(source_digest(root), expected)
            (root / 'core/example.py').write_text('changed runtime source', encoding='utf-8')
            self.assertNotEqual(source_digest(root), expected)


class LocalNoSignWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def test_real_main_window_retains_media_controls_without_application_update(self):
        from PySide6.QtCore import QCoreApplication, QEvent
        from PySide6.QtWidgets import QPushButton
        from ui.main_window import MainWindow
        from utils.config import ConfigStore

        with tempfile.TemporaryDirectory() as directory, patch.object(MainWindow, 'detect_tools', lambda self: None):
            store = ConfigStore(Path(directory) / 'config.json')
            window = MainWindow(store)
            try:
                window.show()
                self.app.processEvents()
                self.assertTrue(window.start_button.isEnabled())
                self.assertTrue(window.discovery_button.isEnabled())
                self.assertIsNotNone(window.queue)
                self.assertIsNotNone(window.library_service)
                self.assertEqual(window.browser_profile_directory, Path(directory) / 'BrowserProfile')
                self.assertFalse(hasattr(window, 'update_button'))
                self.assertFalse(hasattr(window, '_update_dialog'))
                self.assertFalse(hasattr(window, 'show_update_dialog'))
                self.assertFalse(hasattr(window, '_startup_update_check'))
                self.assertNotIn('更新与版本管理', [button.text() for button in window.findChildren(QPushButton)])
                window.url.setText('https://example.invalid/media.mp4?sign=synthetic&t=123')
                self.app.processEvents()
                self.assertFalse(window.signature_hint.isHidden(), '媒体URL时效提示必须保留')
                self.assertFalse((Path(directory) / 'Updates').exists())
            finally:
                window.close()
                deadline = time.monotonic() + 15
                while (not window.storage_service.is_closed or not window.library_service.is_closed
                       or not window.batch_controller.is_closed or window.isVisible()):
                    self.app.processEvents()
                    if time.monotonic() >= deadline:
                        self.fail('本地窗口的数据服务未在期限内正常退出')
                    time.sleep(.005)
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.app.processEvents()


if __name__ == '__main__':
    unittest.main()
