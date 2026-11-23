"""本地有序图文与配乐夹具；不访问抖音或用户会话。"""
from io import BytesIO
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading
import wave


class ImagePostFixture:
    def __init__(self):
        from PySide6.QtCore import QBuffer, QIODevice
        from PySide6.QtGui import QImage, QColor
        self.assets, self.requests = {}, []
        for index, (color, dimensions) in enumerate((('#ff0000', (128, 72)),
                                                    ('#00ff00', (72, 128)), ('#0000ff', (127, 71)))):
            image = QImage(*dimensions, QImage.Format.Format_RGB32)
            image.fill(QColor(color))
            buffer = QBuffer()
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            assert image.save(buffer, 'PNG')
            self.assets[f'/image/{index}.png'] = (bytes(buffer.data()), 'image/png')
        stream = BytesIO()
        with wave.open(stream, 'wb') as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(16000)
            audio.writeframes(b'\0\0' * 16000)
        self.assets['/music.wav'] = (stream.getvalue(), 'audio/wav')
        self.assets['/error.png'] = (b'<html>login required</html>', 'text/html')
        self.assets['/broken.png'] = (b'not a real image', 'image/png')
        self.assets['/truncated.png'] = (self.assets['/image/0.png'][0][:-12], 'image/png')
        self.assets['/'] = (b'<html><title>Local image-post fixture</title></html>', 'text/html')
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                owner.requests.append((self.path, dict(self.headers)))
                body, mime = owner.assets.get(self.path, (b'', 'text/plain'))
                self.send_response(200 if self.path in owner.assets else 404)
                self.send_header('Content-Type', mime)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f'http://127.0.0.1:{self.server.server_port}'

    def post(self, work_id='1234567890123456789', *, audio=True):
        result = {'aweme_id': work_id, 'desc': '本地图文顺序与配乐夹具',
                  'images': [{'url_list': [self.base + f'/image/{index}.png'], 'width': 128, 'height': 72}
                             for index in range(3)]}
        if audio:
            result['music'] = {'play_url': {'url_list': [self.base + '/music.wav']}, 'duration': 1}
        return result

    def plan(self, *, audio=True):
        from core.image_post import validate_plan
        return validate_plan({'version': 1, 'work_id': '1234567890123456789',
            'page_url': 'https://www.douyin.com/note/1234567890123456789', 'title': '本地合成',
            'images': [{'url': self.base + f'/image/{index}.png', 'headers': {'X-Photo-Fixture': 'synthetic'},
                        'width': 128, 'height': 72} for index in range(3)],
            'audio': {'url': self.base + '/music.wav', 'headers': {}, 'duration': 1} if audio else None,
            'slide_seconds': .5})

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
