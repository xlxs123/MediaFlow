"""打包 EXE 内实际窗口/候选/队列/FFmpeg验收；数据全部来自本地夹具。"""
from pathlib import Path
import json
import time
from unittest.mock import patch

from PySide6.QtWidgets import QMessageBox
from PySide6.QtCore import QCoreApplication, QEvent

from core.douyin_image_post import DouyinImagePostResolver
from core.resolver_models import PageContext
from core.media_discovery import MediaDiscoveryService
from tests.image_post_fixture import ImagePostFixture
from ui.main_window import MainWindow
from utils.config import ConfigStore
from utils.build_info import runtime_identity


def run_image_post_acceptance(app, args):
    output = Path(args[args.index('--image-post-check') + 1]).resolve()
    output.mkdir(parents=True, exist_ok=True)
    app.setQuitOnLastWindowClosed(False)
    fixture = ImagePostFixture()
    window = None
    report = {'passed': False, 'scope': 'local_fixture_packaged_exe', 'runtime': runtime_identity(), 'checks': []}

    def wait(predicate, seconds=45):
        deadline = time.monotonic() + seconds
        while not predicate():
            app.processEvents()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            if time.monotonic() >= deadline:
                raise AssertionError('图文验收等待超时')
            time.sleep(.01)
        app.processEvents()

    try:
        window = MainWindow(ConfigStore(output / 'config.json'))
        window.showMinimized()
        wait(lambda: window.detector is None)
        window.output_directory.setText(str(output / 'downloads'))
        page = 'https://www.douyin.com/note/1234567890123456789'
        resolved = DouyinImagePostResolver().resolve(PageContext(page, fixture.post()))
        assert resolved.success, resolved.diagnostics
        service = MediaDiscoveryService()
        service.consume_resolver(resolved.candidates[0])
        candidate = next(item for item in service.ranked(include_low=True) if item.media_type == 'ImagePost')
        dialog = window.open_discovery(activate=False)
        dialog._update_candidates([candidate], 'IMAGE_POST', dialog.worker.generation)
        # Qt 在新卡片被加入布局、重新设置父对象后投递延迟 show 事件。
        # 检查事件处理后的真实显示状态，不能在布局调用返回的瞬间判断。
        app.processEvents()
        assert dialog.table.rowCount() == 1 and not dialog.table.isRowHidden(0)
        assert not dialog._candidate_cards[candidate.id].isHidden(), '图文不能被视频低评分折叠规则隐藏'
        dialog.table.selectRow(0)
        dialog._selection_changed(user=True)
        dialog.image_seconds.setValue(.5)
        with patch('ui.discovery_dialog.QMessageBox.question', return_value=QMessageBox.StandardButton.Yes):
            dialog.confirm()
        wait(lambda: window._discovery_dialog is None, 20)
        assert window._discovery_metadata['image_post']['slide_seconds'] == .5
        report['checks'].append('低视频评分的图文结构单独展示并经明确确认导入，评分未提高')
        window.filename.setText('图文顺序配乐验收')
        warnings = []
        with patch('ui.main_window.QMessageBox.warning', side_effect=lambda *args: warnings.append(str(args[2]))):
            job = window.add_current_to_queue()
        assert job is not None, warnings or window.status_label.text()
        window.start_queue()
        wait(lambda: job.worker is None and job.state in ('completed', 'failed'), 120)
        assert job.result and job.result.get('success'), job.result
        report['checks'].append('现有任务队列驱动图片下载、合成、完整解码和安全提交')
        report.update(files=job.result['files'], output_validation=job.result['output_validation'])
        report['passed'] = True
    except Exception as error:
        report['error'] = str(error)
    finally:
        if window:
            window.close()
            wait(lambda: not window.isVisible() and window.storage_service.is_closed
                 and window.library_service.is_closed and window.batch_controller.is_closed, 20)
        fixture.close()
        (output / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return 0 if report['passed'] else 1
