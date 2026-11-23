"""仅解析当前抖音作品已取得的图文数据；不导航、不请求接口或猜测图片地址。"""
from __future__ import annotations

from html.parser import HTMLParser
import json
import math
import re
from urllib.parse import unquote, urlsplit

from core.discovery_models import MediaCandidate
from core.errors import MediaCheckError
from core.image_post import DEFAULT_SLIDE_SECONDS, MAX_IMAGES, validate_plan, work_id_from_url
from core.request_context import RequestContext, validate_url
from core.resolver_models import ResolveResult
from core.site_resolvers import SiteResolver


MAX_JSON_BYTES = 4 * 1024 * 1024
MAX_TOTAL_BYTES = 12 * 1024 * 1024
MAX_JSON_DEPTH = 32
MAX_JSON_NODES = 20000
MAX_SOURCES = 48
MAX_OBSERVATIONS = 512
_IDS = ('aweme_id', 'awemeId', 'item_id', 'itemId')
_IMAGES = ('images', 'image_list', 'imageList')
_POST_INFO = ('image_post_info', 'imagePostInfo')
_MUSIC = ('music', 'music_info', 'musicInfo')


class _Invalid(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _invalid(message='当前图文数据结构不完整。'):
    raise _Invalid('IMAGE_POST_DATA_INVALID', message)


def _host(url):
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or '').lower()
        return host if parsed.scheme in ('http', 'https') and (host == 'douyin.com' or host.endswith('.douyin.com')) else ''
    except (TypeError, ValueError):
        return ''


def _url(value):
    if (not isinstance(value, str) or not value or len(value) > 16384
            or '\\' in value or any(char.isspace() or ord(char) == 127 for char in value)):
        _invalid('当前图文包含无效的资源地址。')
    try:
        validate_url(value)
    except (MediaCheckError, TypeError, ValueError):
        _invalid('当前图文包含无效的 HTTP 资源地址。')
    return value


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            _invalid('图文 JSON 含重复字段，不能确定作品数据。')
        result[key] = value
    return result


class _Scripts(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.active = False
        self.parts = []
        self.scripts = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() == 'script' and dict(attrs).get('id') in ('RENDER_DATA', '__NEXT_DATA__', '__REHYDRATION_DATA__'):
            self.active = True
            self.parts = []

    def handle_data(self, data):
        if self.active:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == 'script' and self.active:
            self.scripts.append(''.join(self.parts))
            self.active = False


class _Inputs:
    def __init__(self):
        self.bytes = 0
        self.sources = 0
        self.nodes = 0

    def _size(self, text):
        try:
            size = len(text.encode('utf-8'))
        except UnicodeError:
            _invalid('图文数据不是有效的 Unicode。')
        self.bytes += size
        if size > MAX_JSON_BYTES or self.bytes > MAX_TOTAL_BYTES:
            raise _Invalid('IMAGE_POST_LIMIT', '图文数据超过大小限制，未生成候选。')

    def read(self, value):
        self.sources += 1
        if self.sources > MAX_SOURCES:
            raise _Invalid('IMAGE_POST_LIMIT', '图文数据来源过多，未生成候选。')
        if isinstance(value, bytes):
            if len(value) > MAX_JSON_BYTES:
                raise _Invalid('IMAGE_POST_LIMIT', '图文数据超过大小限制，未生成候选。')
            try:
                value = value.decode('utf-8-sig')
            except UnicodeError:
                _invalid('图文 JSON 编码无效。')
        if isinstance(value, str):
            self._size(value)
            text = value.strip()
            if text.startswith('<'):
                parser = _Scripts()
                parser.feed(text)
                return [item for script in parser.scripts for item in self.read(script)]
            if re.match(r'^%(?:7[bB]|5[bB])', text):
                text = unquote(text, encoding='utf-8', errors='strict')
            try:
                value = json.loads(text, object_pairs_hook=_pairs,
                                   parse_constant=lambda _value: _invalid('图文 JSON 包含无效数值。'))
            except (ValueError, RecursionError, UnicodeError) as error:
                if isinstance(error, _Invalid):
                    raise
                _invalid('当前图文数据不是严格 JSON。')
        elif isinstance(value, list) and value and all(isinstance(item, str) for item in value):
            return [item for source in value for item in self.read(source)]
        return [self._tree(value)]

    def _tree(self, root):
        pending = [(root, 0)]
        visited = set()
        while pending:
            value, depth = pending.pop()
            self.nodes += 1
            if depth > MAX_JSON_DEPTH or self.nodes > MAX_JSON_NODES:
                raise _Invalid('IMAGE_POST_LIMIT', '图文数据超过深度或节点限制，未生成候选。')
            if isinstance(value, (dict, list)):
                if id(value) in visited:
                    _invalid('图文数据包含循环或重复对象。')
                visited.add(id(value))
                if isinstance(value, dict):
                    if any(not isinstance(key, str) or len(key) > 256 for key in value):
                        _invalid()
                    children = value.values()
                else:
                    children = value
                pending.extend((child, depth + 1) for child in children)
            elif isinstance(value, str):
                self._size(value)
            elif value is None or type(value) in (int, bool):
                pass
            elif type(value) is float and math.isfinite(value):
                pass
            else:
                _invalid()
        return root


def _ids(value):
    result = []
    for key in _IDS:
        if key not in value:
            continue
        item = value[key]
        if type(item) is int:
            item = str(item)
        if not isinstance(item, str) or not re.fullmatch(r'\d{5,24}', item):
            continue
        result.append(item)
    return result


def _walk(root):
    pending = [root]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            yield value
            pending.extend(reversed(tuple(value.values())))
        elif isinstance(value, list):
            pending.extend(reversed(value))


def _choice(value):
    if isinstance(value, str):
        return _url(value)
    if not isinstance(value, dict):
        _invalid()
    for key in ('url_list', 'urlList', 'download_url_list', 'downloadUrlList'):
        if key not in value or value[key] is None:
            continue
        urls = value[key]
        if not isinstance(urls, list) or not urls or len(urls) > 32:
            _invalid('图文资源地址列表无效。')
        for url in urls:
            try:
                return _url(url)
            except _Invalid:
                continue
        _invalid('图文资源未提供可用的 HTTP 地址。')
    _invalid('图文资源缺少原始地址列表。')


def _dimension(value, key):
    number = value.get(key, 0)
    if type(number) is not int or not 0 <= number <= 32768:
        _invalid('图文图片尺寸无效。')
    return number


def _safe_ua(value):
    return value if isinstance(value, str) and len(value) <= 2048 and not any(ord(c) < 32 or ord(c) == 127 for c in value) else ''


def _fallback_headers(page, observations):
    snapshot = page.dom_snapshot if isinstance(page.dom_snapshot, dict) else {}
    ua = _safe_ua(snapshot.get('user_agent') or snapshot.get('userAgent'))
    if not ua:
        for observation in reversed(observations):
            if _host(observation.context.url) == _host(page.url):
                ua = _safe_ua(observation.context.user_agent)
                if ua:
                    break
    return {'referer': page.url, **({'user-agent': ua} if ua else {})}


def _headers(url, observations, fallback):
    for observation in reversed(observations):
        context = observation.context
        if (observation.context_complete and context.method == 'GET'
                and url in (context.url, context.original_url, context.final_url)):
            return dict(context.headers)
    return dict(fallback)


def _containers(post, work_id):
    result = [post]
    for key in _POST_INFO:
        if post.get(key) is None:
            continue
        child = post[key]
        if not isinstance(child, dict):
            _invalid()
        if any(item != work_id for item in _ids(child)):
            _invalid('图文详情与当前作品 ID 不一致。')
        result.append(child)
    return result


def _image_sequences(containers, observations, fallback):
    sequences = []
    for container in containers:
        for key in _IMAGES:
            values = container.get(key)
            if values is None or values == []:
                continue
            if not isinstance(values, list) or not 1 <= len(values) <= MAX_IMAGES:
                _invalid('图文图片数量或顺序结构无效。')
            images = []
            for value in values:
                if not isinstance(value, dict):
                    _invalid('图文图片条目无效。')
                source = value
                if not any(name in value for name in ('url_list', 'urlList', 'download_url_list', 'downloadUrlList')):
                    source = value.get('display_image', value.get('displayImage'))
                url = _choice(source)
                dimensions = source if isinstance(source, dict) else value
                images.append({'url': url, 'headers': _headers(url, observations, fallback),
                               'width': _dimension(dimensions, 'width'), 'height': _dimension(dimensions, 'height')})
            sequences.append(images)
    return sequences


def _audio(containers, observations, fallback):
    items = []
    for container in containers:
        for key in _MUSIC:
            music = container.get(key)
            if music is None:
                continue
            if not isinstance(music, dict):
                _invalid('图文配乐结构无效。')
            for play_key in ('play_url', 'playUrl'):
                if music.get(play_key) is None:
                    continue
                url = _choice(music[play_key])
                duration = music.get('duration', 0)
                if 'duration' not in music:
                    duration = music.get('duration_ms', music.get('durationMs', 0))
                    if type(duration) in (int, float):
                        duration /= 1000
                if type(duration) not in (int, float) or not math.isfinite(duration) or not 0 <= duration <= 86400:
                    _invalid('图文配乐时长无效。')
                items.append({'url': url, 'headers': _headers(url, observations, fallback), 'duration': duration})
    if len({item['url'] for item in items}) > 1:
        _invalid('同一图文作品存在相互冲突的配乐地址。')
    return items[0] if items else None


class DouyinImagePostResolver(SiteResolver):
    resolver_id = 'douyin.image-post'

    def can_handle(self, page):
        return bool(_host(getattr(page, 'url', '')))

    def _failure(self, code, message, work_id=''):
        return ResolveResult(resolver_id=self.resolver_id, diagnostics=[{
            'resolver_id': self.resolver_id, 'error_code': code, 'message': message, 'video_id': work_id}])

    def resolve(self, page):
        work_id = work_id_from_url(page.url)
        if not self.can_handle(page) or not work_id:
            return self._failure('IMAGE_POST_CURRENT_ID_REQUIRED', '请打开明确的抖音作品页；作品 ID 缺失或互相冲突。')
        observations = tuple(page.observations)[-MAX_OBSERVATIONS:]
        fallback = _fallback_headers(page, observations)
        inputs = _Inputs()
        sources = []
        if page.next_data is not None:
            sources.append(page.next_data)
        snapshot = page.dom_snapshot if isinstance(page.dom_snapshot, dict) else {}
        if snapshot.get('image_post_data') is not None:
            sources.append(snapshot['image_post_data'])
        for observation in observations:
            context = observation.context
            if (_host(context.final_url) and context.method in ('GET', 'POST') and observation.context_complete
                    and observation.body_complete and observation.body and 200 <= observation.status < 300
                    and ('json' in observation.content_type.lower() or '/aweme/' in urlsplit(context.final_url).path)):
                sources.append(observation.body)
        sequences, audios, titles = [], [], []
        try:
            for source in sources:
                for root in inputs.read(source):
                    for post in _walk(root):
                        ids = _ids(post)
                        if work_id not in ids:
                            continue
                        if any(item != work_id for item in ids):
                            _invalid('同一图文条目存在冲突的作品 ID。')
                        containers = _containers(post, work_id)
                        found = _image_sequences(containers, observations, fallback)
                        if not found:
                            continue
                        sequences.extend(found)
                        audio = _audio(containers, observations, fallback)
                        if audio is not None:
                            audios.append(audio)
                        title = post.get('desc') or post.get('title') or ''
                        if title and (not isinstance(title, str) or len(title) > 1024):
                            _invalid('图文标题格式无效。')
                        if title:
                            titles.append(title)
            if not sequences:
                return self._failure('IMAGE_POST_DATA_UNAVAILABLE', '尚未取得与当前作品 ID 对应的有序图文数据。', work_id)
            if len({tuple(image['url'] for image in sequence) for sequence in sequences}) != 1:
                _invalid('同一图文作品存在相互冲突的图片顺序或地址，需重新加载。')
            if len({item['url'] for item in audios}) > 1:
                _invalid('同一图文作品存在相互冲突的配乐，需重新加载。')
            plan = validate_plan({'version': 1, 'work_id': work_id, 'page_url': page.url,
                                  'title': titles[0] if titles else '图文作品 ' + work_id,
                                  'images': sequences[0], 'audio': audios[0] if audios else None,
                                  'slide_seconds': DEFAULT_SLIDE_SECONDS},
                                 expected_work_id=work_id, expected_page_url=page.url)
        except (_Invalid, ValueError, TypeError, RecursionError, UnicodeError) as error:
            return self._failure(getattr(error, 'code', 'IMAGE_POST_DATA_INVALID'),
                                 str(error) if isinstance(error, _Invalid) else '当前图文方案无效，未生成可下载候选。', work_id)
        candidate = MediaCandidate(id='douyin-image-post-' + work_id, request_context=RequestContext(page.url),
                                   media_type='ImagePost', source_type='图文 → MP4', sources={'Resolver'},
                                   confirmed=True, validated=False, drm=None, duration=None,
                                   classification='IMAGE_POST', metadata={
                                       'image_post': plan, 'video_id': work_id, 'page_url': page.url,
                                       'title': plan['title'], 'track_output_extension': 'mp4',
                                       'resource_role': 'image_post', 'resolver_id': self.resolver_id,
                                       'resolver_verified': False})
        return ResolveResult(success=True, candidates=[candidate], resolver_id=self.resolver_id, diagnostics=[{
            'resolver_id': self.resolver_id, 'video_id': work_id, 'error_code': '',
            'message': '已识别当前作品的有序图片；这是图文合成方案，需确认后生成 MP4。'}])
