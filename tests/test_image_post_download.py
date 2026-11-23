from copy import deepcopy
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest

from core.downloader import DownloadRequest
from core.image_post_download import download_image_post
from core.process_tree import NO_WINDOW
from core.yt_dlp_manager import APP_DIR
from tests.image_post_fixture import ImagePostFixture


class ImagePostDownloadTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.fixture = ImagePostFixture()

    def tearDown(self):
        self.fixture.close()
        self.temporary.cleanup()

    def request(self, *, audio=True):
        plan = self.fixture.plan(audio=audio)
        return DownloadRequest(str(APP_DIR / 'tools/yt-dlp.exe'), plan['page_url'], str(self.root),
            filename='图文测试', ffmpeg_path=str(APP_DIR / 'tools/ffmpeg.exe'),
            ffprobe_path=str(APP_DIR / 'tools/ffprobe.exe'), download_protocol='ImagePost',
            output_extension='mp4', media_metadata={'image_post': plan})

    def test_real_mp4_order_duration_audio_and_cache_cleanup(self):
        request = self.request()
        result = download_image_post(request, threading.Event())
        self.assertTrue(result['success'], result)
        info = result['output_validation'][0]
        self.assertEqual(len(info['video_streams']), 1)
        self.assertEqual(len(info['audio_streams']), 1)
        self.assertAlmostEqual(info['duration'], 1.5, delta=.3)
        for index, moment in enumerate((.2, .7, 1.2)):
            rgb = subprocess.run([request.ffmpeg_path, '-v', 'error', '-ss', str(moment), '-i', result['files'][0],
                '-frames:v', '1', '-vf', 'format=rgb24,crop=1:1:64:36', '-f', 'rawvideo', '-'],
                capture_output=True, timeout=20, creationflags=NO_WINDOW)
            self.assertEqual(rgb.returncode, 0, rgb.stderr)
            self.assertEqual(len(rgb.stdout), 3)
            self.assertGreater(rgb.stdout[index], 180)
            self.assertTrue(all(value < 60 for other, value in enumerate(rgb.stdout) if other != index), rgb.stdout)
        self.assertFalse(list(Path(request.temporary_directory).rglob('frame_*.png')))
        self.assertTrue(all(headers.get('X-Photo-Fixture') == 'synthetic'
                            for path, headers in self.fixture.requests if path.startswith('/image/')))

    def test_silent_album(self):
        result = download_image_post(self.request(audio=False), threading.Event())
        self.assertTrue(result['success'], result)
        self.assertEqual(result['output_validation'][0]['audio_streams'], [])

    def test_jpeg_and_webp_content_do_not_depend_on_url_extension(self):
        from PySide6.QtCore import QBuffer, QIODevice
        from PySide6.QtGui import QImage
        original = self.fixture.assets['/image/0.png'][0]
        for fmt in ('JPEG', 'WEBP'):
            with self.subTest(format=fmt):
                image = QImage.fromData(original)
                buffer = QBuffer(); buffer.open(QIODevice.OpenModeFlag.WriteOnly)
                self.assertTrue(image.save(buffer, fmt))
                self.fixture.assets['/image/0.png'] = (bytes(buffer.data()), 'image/' + fmt.lower())
                request = self.request(audio=False)
                request.filename += fmt
                result = download_image_post(request, threading.Event())
                self.assertTrue(result['success'], result)

    def test_html_and_corrupt_images_never_publish(self):
        for route in ('/error.png', '/broken.png', '/truncated.png'):
            with self.subTest(route=route):
                request = self.request()
                request.filename += route.split('/')[1].replace('.', '_')
                request.media_metadata['image_post']['images'][0]['url'] = self.fixture.base + route
                result = download_image_post(request, threading.Event())
                self.assertFalse(result['success'])
                self.assertEqual(result['files'], [])
                self.assertFalse((self.root / (request.filename + '.mp4')).exists())

    def test_cancel_during_materials_never_publishes(self):
        request = self.request()
        cancel = threading.Event()
        result = download_image_post(request, cancel,
            progress=lambda value: cancel.set() if value.get('image_index') == 1 else None)
        self.assertTrue(result['cancelled'], result)
        self.assertFalse(result['success'])
        self.assertFalse((self.root / '图文测试.mp4').exists())

    def test_existing_output_preserved(self):
        request = self.request(audio=False)
        target = self.root / '图文测试.mp4'
        target.write_bytes(b'existing-user-file')
        result = download_image_post(request, threading.Event())
        self.assertFalse(result['success'])
        self.assertEqual(result['error_code'], 'OUTPUT_EXISTS')
        self.assertEqual(target.read_bytes(), b'existing-user-file')
