from copy import deepcopy
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QMessageBox, QDoubleSpinBox
from core.media_discovery import MediaDiscoveryService
from core.media_groups import available_candidate
from core.douyin_image_post import DouyinImagePostResolver
from core.resolver_models import PageContext
from tests.test_douyin_image_post import PAGE, post
from tests.test_rou_current_ui import DialogHarness


class ImagePostIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def candidate(self):
        original = DouyinImagePostResolver().resolve(PageContext(PAGE, post())).candidates[0]
        service = MediaDiscoveryService()
        service.consume_resolver(original)
        return next(item for item in service.ranked(include_low=True) if item.media_type == 'ImagePost')

    def test_structure_eligibility_does_not_raise_video_authenticity_score(self):
        candidate = self.candidate()
        self.assertTrue(available_candidate(candidate), candidate.unavailable_reasons)
        self.assertLess(candidate.confidence, 40)
        self.assertIsNone(candidate.duration)
        self.assertTrue(candidate.requires_confirmation)
        candidate.metadata['image_post']['work_id'] = '9876543210987654321'
        self.assertFalse(available_candidate(candidate))

    def test_photo_is_visible_and_requires_explicit_confirmation(self):
        dialog = DialogHarness()
        # 既有 Harness 隔离浏览器且不调用生产 _build_ui；真实控件构造另由打包 EXE 验收。
        dialog.image_seconds = QDoubleSpinBox(dialog)
        dialog.image_seconds.setRange(.5, 30)
        dialog.image_seconds.setValue(3)
        imported = []
        dialog.media_selected.connect(imported.append)
        candidate = self.candidate()
        try:
            dialog._update_candidates([candidate], 'IMAGE_POST', dialog.worker.generation)
            self.assertEqual(dialog.table.rowCount(), 1)
            self.assertFalse(dialog.table.isRowHidden(0))
            dialog.table.selectRow(0)
            dialog._selection_changed(user=True)
            self.assertTrue(dialog.confirm_button.isEnabled())
            dialog.image_seconds.setValue(.5)
            with patch('ui.discovery_dialog.QMessageBox.question', return_value=QMessageBox.StandardButton.No):
                dialog.confirm()
            self.assertEqual(imported, [])
            with patch('ui.discovery_dialog.QMessageBox.question', return_value=QMessageBox.StandardButton.Yes):
                dialog.confirm()
            self.assertEqual(len(imported), 1)
            self.assertEqual(imported[0].metadata['image_post']['slide_seconds'], .5)
        finally:
            dialog._closing = True
            dialog.deleteLater()
            self.app.processEvents()

    def test_queue_restore_preserves_plan_only_in_encrypted_context(self):
        import tempfile
        from pathlib import Path
        from core.downloader import DownloadRequest
        from core.download_queue import DownloadQueue
        from core.task_store import TaskStore
        from core.yt_dlp_manager import APP_DIR
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            plan = self.candidate().metadata['image_post']
            plan['images'][0]['headers']['cookie'] = 'synthetic-image-secret'
            request = DownloadRequest('', plan['page_url'], str(root), filename='图文恢复',
                ffmpeg_path=str(APP_DIR / 'tools/ffmpeg.exe'), download_protocol='ImagePost',
                output_extension='mp4', media_metadata={'image_post': plan})
            store = TaskStore(root / 'tasks.json')
            first = DownloadQueue(task_store=store)
            first.add(request)
            self.assertTrue(first.save_tasks())
            content = store.path.read_text('utf-8')
            self.assertNotIn('synthetic-image-secret', content)
            self.assertNotIn('first.webp', content)
            restored = DownloadQueue(task_store=TaskStore(store.path))
            jobs = restored.restore_tasks()
            self.assertEqual(len(jobs), 1)
            self.assertFalse(jobs[0].context_error)
            self.assertEqual(jobs[0].request.download_protocol, 'ImagePost')
            self.assertEqual(jobs[0].request.media_metadata['image_post'], plan)
            first.shutdown(); restored.shutdown()

    def test_current_photo_dom_resolves_before_delayed_page_load(self):
        from PySide6.QtCore import QUrl
        dialog = DialogHarness()
        try:
            dialog._page_loaded = False
            dialog._document_ready = True
            dialog.page.url.return_value = QUrl(PAGE)
            dialog._last_dom = {'page_url': PAGE, 'image_post_data': [post()]}
            dialog._resolve_page()
            self.assertTrue(dialog.worker.submit.called)
            kind, context = dialog.worker.submit.call_args.args
            self.assertEqual(kind, 'page')
            self.assertEqual(context.url, PAGE)
            dialog.worker.submit.reset_mock()
            dialog._last_dom['page_url'] = PAGE.replace('1234567890123456789', '9876543210987654321')
            dialog._resolve_page()
            self.assertFalse(dialog.worker.submit.called)
        finally:
            dialog._closing = True
            dialog.deleteLater()
            self.app.processEvents()
