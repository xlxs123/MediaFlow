"""将确认过的图文素材合成 MP4；网络、进程和最终提交复用原有边界。"""
from __future__ import annotations

import json
import math
import os
import re
from fractions import Fraction
from pathlib import Path
import queue
import subprocess
import threading
import time
import uuid

from core.errors import MediaCheckCancelled, MediaCheckError
from core.http_client import ContextHttpClient, cancelled
from core.image_post import validate_plan, plan_fingerprint
from core.output_validator import validate_output, _probe_file, _find_ffprobe
from core.process_tree import NO_WINDOW, ProcessTree
from core.recovery_workspace import RecoveryWorkspace
from core.request_context import RequestContext
from core.tool_manager import ToolManager, APP_DIR

MAX_IMAGE_BYTES = 32 * 1024 * 1024
MAX_AUDIO_BYTES = 128 * 1024 * 1024
MAX_TOTAL_BYTES = 512 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000


def _error(message, code='IMAGE_POST_INVALID'):
    return MediaCheckError(message, code)


def _run(args, cancel_event, *, duration=0, progress=None, timeout=120):
    """只运行本地文件命令；同时排空有限进度，取消整个自有进程树。"""
    cancelled(cancel_event)
    process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, shell=False, creationflags=NO_WINDOW,
                               start_new_session=os.name != 'nt')
    tree = ProcessTree(process)
    events = queue.Queue(maxsize=128)

    def read_progress():
        try:
            for line in iter(process.stdout.readline, b''):
                if len(line) < 4096:
                    try:
                        events.put_nowait(line)
                    except queue.Full:
                        pass
        except (OSError, ValueError):
            pass

    reader = threading.Thread(target=read_progress, daemon=True, name='image-post-progress')
    reader.start()
    deadline = time.monotonic() + timeout
    try:
        while process.poll() is None:
            cancelled(cancel_event)
            if time.monotonic() >= deadline:
                raise _error('图文合成超过有界执行期限，暂存素材已保留。', 'IMAGE_POST_RENDER_TIMEOUT')
            try:
                line = events.get(timeout=.05).decode('ascii', 'ignore').strip()
            except queue.Empty:
                continue
            if duration and progress and line.startswith('out_time_us='):
                try:
                    elapsed = max(0, float(line.partition('=')[2]) / 1_000_000)
                    progress({'percent': min(99, elapsed / duration * 100), 'stage': '图文合成'})
                except ValueError:
                    pass
        if process.returncode != 0:
            raise _error('FFmpeg 未能完成图文合成，请检查图片或配乐格式；暂存文件已保留。', 'IMAGE_POST_RENDER_FAILED')
    finally:
        if process.poll() is None:
            tree.terminate()
        tree.close()
        reader.join(timeout=2)
        process.stdout.close()


def _download(client, asset, folder, limit, total, cancel_event):
    cancelled(cancel_event)
    path = folder / ('asset-' + uuid.uuid4().hex + '.bin')
    deadline = time.monotonic() + 120
    try:
        with client.open(RequestContext(asset['url'], headers=asset['headers'])) as response:
            if response.status == 206:
                match = re.fullmatch(r'bytes 0-(\d+)/(\d+)', response.response_headers.get('content-range', ''))
                if not match or int(match[1]) + 1 != int(match[2]):
                    raise _error('图文素材只返回局部范围，无法确认完整资源。')
            elif response.status != 200:
                raise _error('图文素材没有返回完整资源，不能把局部内容合成为视频。')
            kind = response.content_type.split(';')[0].strip()
            if kind in ('text/html', 'application/json', 'application/xhtml+xml'):
                raise _error('图文素材返回了网页或错误信息，请在当前作品页重新分析。')
            advertised = response.response_headers.get('content-length')
            try:
                expected = int(advertised) if advertised is not None else None
            except ValueError:
                raise _error('图文素材的资源长度无效。') from None
            if expected is not None and not 0 < expected <= limit:
                raise _error('图文素材为空或超过大小限制。')
            size = 0
            with path.open('xb') as destination:
                while True:
                    cancelled(cancel_event)
                    if time.monotonic() >= deadline:
                        raise _error('读取图文素材超时，请重新分析或重试。', 'IMAGE_POST_READ_TIMEOUT')
                    block = response.read(128 * 1024)
                    if not block:
                        break
                    size += len(block)
                    total[0] += len(block)
                    if size > limit or total[0] > MAX_TOTAL_BYTES:
                        raise _error('图文素材超过单项或总大小限制。')
                    destination.write(block)
            if not size or expected is not None and size != expected:
                raise _error('图文素材下载不完整，不能继续合成。')
        return path
    except BaseException:
        # 仅删除本函数独占创建的、不完整临时文件。
        path.unlink(missing_ok=True)
        raise


def _image(path, ffmpeg, probe, cancel_event):
    from PySide6.QtGui import QImageReader
    with path.open('rb') as source:
        header = source.read(64)
        source.seek(max(0, path.stat().st_size - 16))
        tail = source.read()
    if header.startswith(b'\x89PNG\r\n\x1a\n') and not tail.endswith(b'\0\0\0\0IEND\xaeB`\x82'):
        raise _error('PNG 图片缺少完整结束块，不能合成。')
    if header.startswith(b'\xff\xd8') and not tail.rstrip(b'\0\r\n ').endswith(b'\xff\xd9'):
        raise _error('JPEG 图片不完整，不能合成。')
    if header.startswith(b'RIFF') and header[8:12] == b'WEBP' and int.from_bytes(header[4:8], 'little') + 8 != path.stat().st_size:
        raise _error('WebP 图片长度不完整，不能合成。')
    reader = QImageReader(str(path))
    reader.setDecideFormatFromContent(True)
    reader.setAutoTransform(True)
    fmt = bytes(reader.format()).lower()
    if reader.supportsAnimation() and reader.imageCount() > 1:
        raise _error('该作品包含动图，当前静态图文合成不会只截取第一帧；请使用原生视频入口。')
    if fmt not in (b'jpeg', b'jpg', b'png', b'webp', b'avif'):
        with path.open('rb') as source:
            header = source.read(64)
        if b'ftypavif' not in header:
            raise _error('图文素材不是支持的 JPEG、PNG、WebP 或 AVIF 图片。')
        info = _probe_file(path, probe, cancel_event)
        streams = [stream for stream in info.get('streams', []) if stream.get('codec_type') == 'video']
        if len(streams) != 1:
            raise _error('AVIF 图片没有可解码的单个图像轨道。')
        width, height = streams[0].get('width', 0), streams[0].get('height', 0)
        if not 0 < width * height <= MAX_IMAGE_PIXELS:
            raise _error('图片像素数超出安全限制。')
        converted = path.with_suffix('.png')
        _run([ffmpeg, '-v', 'error', '-nostdin', '-n', '-xerror', '-max_alloc', '67108864',
              '-protocol_whitelist', 'file,pipe', '-i', str(path), '-frames:v', '1',
              '-threads', '1', str(converted)], cancel_event, timeout=45)
        reader = QImageReader(str(converted))
    size = reader.size()
    if size.width() <= 0 or size.height() <= 0 or size.width() * size.height() > MAX_IMAGE_PIXELS:
        raise _error('图片尺寸无效或像素数超出安全限制。')
    image = reader.read()
    if image.isNull():
        raise _error('图片无法完整解码，请重新分析当前图文作品。')
    return image


def download_image_post(request, cancel_event, *, progress=None, status=None, log=None, diagnostic=None):
    progress, status = progress or (lambda _: None), status or (lambda _: None)
    log, diagnostic = log or (lambda _: None), diagnostic or (lambda _: None)
    result = {'success': False, 'cancelled': False, 'files': [], 'error': '', 'error_code': '', 'diagnostic': {}}
    workspace = None
    temporary_files = []
    try:
        plan = validate_plan(request.media_metadata.get('image_post'), expected_page_url=request.url)
        cancelled(cancel_event)
        tools = ToolManager(APP_DIR)
        ffmpeg = tools.locate('ffmpeg', str(request.ffmpeg_path or ''), mode='custom')
        if not ffmpeg:
            raise _error('图文合成需要 FFmpeg，请在工具设置中恢复自动查找。', 'OUTPUT_PROBE_UNAVAILABLE')
        probe = _find_ffprobe(request.ffprobe_path, ffmpeg)
        workspace = RecoveryWorkspace(request, {'image_post': plan_fingerprint(plan)}, 'ImagePost', lock_workspace=True)
        committed = workspace.committed_files()
        if committed:
            validations = [validate_output(path, ffmpeg_path=ffmpeg, ffprobe_path=probe,
                           expected_extension='mp4', cancel_event=cancel_event) for path in committed]
            return {**result, 'success': True, 'files': committed, 'output_validation': validations}
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QColor, QImage, QPainter
        client = ContextHttpClient(cancel_event, timeout=8, concurrency=request.concurrency)
        total, canvas_size = [0], None
        for index, asset in enumerate(plan['images']):
            status(f'正在下载并验证图文图片 {index + 1}/{len(plan["images"])}')
            path = _download(client, asset, workspace.temporary, MAX_IMAGE_BYTES, total, cancel_event)
            temporary_files.extend((path, path.with_suffix('.png')))
            image = _image(path, ffmpeg, probe, cancel_event)
            if canvas_size is None:
                scale = min(1, 1920 / max(image.width(), image.height()))
                canvas_size = tuple(max(2, math.ceil(side * scale / 2) * 2) for side in (image.width(), image.height()))
            canvas = QImage(*canvas_size, QImage.Format.Format_RGB32)
            canvas.fill(QColor('black'))
            scaled = image.scaled(*canvas_size, Qt.AspectRatioMode.KeepAspectRatio,
                                  Qt.TransformationMode.SmoothTransformation)
            painter = QPainter(canvas)
            painter.drawImage((canvas.width() - scaled.width()) // 2, (canvas.height() - scaled.height()) // 2, scaled)
            painter.end()
            frame = workspace.home / f'frame_{index:06d}.png'
            temporary = frame.with_name(uuid.uuid4().hex + '.png')
            if not canvas.save(str(temporary), 'PNG'):
                raise _error('无法写入图文合成帧，请检查磁盘空间。', 'FILE_PERMISSION')
            os.replace(temporary, frame)
            temporary_files.append(frame)
            progress({'image_index': index + 1, 'image_count': len(plan['images']), 'downloaded_bytes': total[0]})
        audio = None
        if plan['audio']:
            status('正在下载并验证图文配乐')
            audio = _download(client, plan['audio'], workspace.temporary, MAX_AUDIO_BYTES, total, cancel_event)
            temporary_files.append(audio)
            raw = _probe_file(audio, probe, cancel_event)
            if not any(stream.get('codec_type') == 'audio' for stream in raw.get('streams', [])):
                raise _error('图文配乐没有可读取的音频轨道。')
        from core.downloader import validate_filename
        filename = validate_filename(request.filename) or 'image-post-' + plan['work_id']
        output = workspace.home / (filename + '.mp4')
        if output.exists():
            if output.is_symlink():
                raise _error('合成输出是外部链接，已停止。', 'RECOVERY_PATH_INVALID')
            # 仅替换本任务尚未提交的生成文件；用户的最终文件从不覆盖。
            output.unlink()
        duration = len(plan['images']) * plan['slide_seconds']
        frame_rate = Fraction(1) / Fraction(str(plan['slide_seconds']))
        args = [ffmpeg, '-v', 'error', '-nostdin', '-n', '-max_alloc', '67108864',
                '-protocol_whitelist', 'file,pipe', '-framerate', f'{frame_rate.numerator}/{frame_rate.denominator}',
                '-start_number', '0', '-i', str(workspace.home / 'frame_%06d.png')]
        if audio:
            args += ['-stream_loop', '-1', '-protocol_whitelist', 'file,pipe', '-i', str(audio)]
        args += ['-map', '0:v:0', '-vf', 'fps=30,format=yuv420p', '-c:v', 'libx264', '-crf', '20',
                 '-preset', 'veryfast', '-threads', '2']
        args += ['-map', '1:a:0', '-c:a', 'aac', '-b:a', '192k'] if audio else ['-an']
        args += ['-t', f'{duration:g}', '-movflags', '+faststart', '-progress', 'pipe:1', str(output)]
        status('正在合成图文 MP4（保持图片顺序与比例）')
        _run(args, cancel_event, duration=duration, progress=progress, timeout=min(1800, max(120, duration * 4)))
        status('正在验证合成视频')
        validation = validate_output(output, ffmpeg_path=ffmpeg, ffprobe_path=probe,
                                     expected_extension='mp4', cancel_event=cancel_event)
        if (len(validation['video_streams']) != 1 or bool(validation['audio_streams']) != bool(audio)
                or abs(validation.get('duration', 0) - duration) > .3):
            raise _error('合成输出的轨道或时长与图文方案不一致。', 'OUTPUT_VALIDATION_ERROR')
        _run([ffmpeg, '-v', 'error', '-nostdin', '-xerror', '-protocol_whitelist', 'file,pipe',
              '-i', str(output), '-f', 'null', '-'], cancel_event, timeout=min(600, max(60, duration * 2)))
        cancelled(cancel_event)
        files = workspace.publish([str(output)], [validation])
        result.update(success=True, files=files, output_validation=[validation])
        for temporary in temporary_files:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                log('有少量合成临时素材仍被占用，成品已验证并保留。')
        status('图文 MP4 合成完成')
        progress({'percent': 100, 'recovery_state': 'completed'})
        log(f'图文合成完成：{len(plan["images"])} 张图片，{duration:g} 秒，' + ('含配乐' if audio else '静音'))
    except MediaCheckCancelled:
        result['cancelled'] = True
        status('图文合成已暂停，未提交不完整文件')
    except Exception as error:
        # 无未脱敏的 URL、headers、外部异常 repr 进入信号或日志。
        result['error_code'] = error.code if isinstance(error, MediaCheckError) else 'IMAGE_POST_FAILED'
        result['error'] = str(error) if isinstance(error, (MediaCheckError, ValueError)) else '图文处理失败，请检查工具、磁盘空间并重新分析当前作品。'
        from utils.security import Redactor
        result['error'] = Redactor().redact(result['error'])
        result['diagnostic'] = {'error_code': result['error_code'], 'stage': '图文下载 / 合成 / 验证'}
        diagnostic(result['diagnostic'])
        status(result['error'])
    finally:
        if workspace:
            if workspace.state.get('status') != 'completed':
                try:
                    workspace.checkpoint(final=True)
                except (OSError, ValueError):
                    log('本次图文检查点未能完整保存；素材保留，最终媒体未覆盖。')
            workspace.close()
    return result
