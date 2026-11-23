"""图文合成的有界数据合同；图片集合不冒充原站的完整视频。"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math
import re
from urllib.parse import parse_qsl, urlsplit

from core.errors import MediaCheckError
from core.request_context import RequestContext, RESOURCE_HEADERS, validate_url

IMAGE_POST_PROTOCOL = 'ImagePost'
MAX_IMAGES = 100
DEFAULT_SLIDE_SECONDS = 3.0
MAX_PLAN_BYTES = 2 * 1024 * 1024


def work_id_from_url(url):
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in ('http', 'https') or not (parsed.hostname == 'douyin.com'
                or (parsed.hostname or '').endswith('.douyin.com')):
            return ''
        values = [value for key, value in parse_qsl(parsed.query)
                  if key in ('modal_id', 'aweme_id', 'item_id')]
        path_id = re.search(r'^/(?:note|video)/(\d{5,24})(?:/|$)', parsed.path)
        if path_id:
            values.append(path_id[1])
        if not values or any(not re.fullmatch(r'\d{5,24}', value) for value in values):
            return ''
        return values[0] if len(set(values)) == 1 else ''
    except (TypeError, ValueError):
        return ''


def _asset(value, *, image=False):
    if not isinstance(value, dict) or not isinstance(value.get('url'), str):
        raise ValueError('图文资源缺少完整 HTTP 地址。')
    url = value['url']
    if len(url) > 16384:
        raise ValueError('图文资源地址过长。')
    try:
        validate_url(url)
        raw_headers = value.get('headers', {})
        if not isinstance(raw_headers, dict) or len(raw_headers) > 96:
            raise ValueError('图文资源请求头格式无效。')
        if any(not isinstance(k, str) or not isinstance(v, str) or len(v) > 16384
               for k, v in raw_headers.items()):
            raise ValueError('图文资源请求头超出限制。')
        headers = RequestContext(url, headers=raw_headers).headers
    except MediaCheckError as error:
        raise ValueError('图文资源地址或请求上下文无效。') from error
    # 获取的是完整图片/配乐，不复用 API 或旧局部请求的实体/范围头。
    result = {'url': url, 'headers': {k: v for k, v in headers.items() if k not in RESOURCE_HEADERS}}
    if image:
        for key in ('width', 'height'):
            dimension = value.get(key, 0)
            if type(dimension) is not int or not 0 <= dimension <= 32768:
                raise ValueError('图文图片尺寸无效。')
            result[key] = dimension
    else:
        duration = value.get('duration', 0)
        if type(duration) not in (int, float) or not math.isfinite(duration) or not 0 <= duration <= 86400:
            raise ValueError('图文配乐时长无效。')
        result['duration'] = float(duration)
    return result


def validate_plan(value, *, expected_work_id='', expected_page_url=''):
    if not isinstance(value, dict) or type(value.get('version')) is not int or value['version'] != 1:
        raise ValueError('不支持的图文合成方案。')
    work_id = value.get('work_id', '')
    page = value.get('page_url', '')
    if not isinstance(work_id, str) or not re.fullmatch(r'\d{5,24}', work_id):
        raise ValueError('图文作品 ID 无效。')
    if work_id_from_url(page) != work_id or expected_work_id and work_id != expected_work_id:
        raise ValueError('图文作品与来源页 ID 不一致。')
    if expected_page_url and work_id_from_url(expected_page_url) != work_id:
        raise ValueError('图文作品与当前页面不一致，请重新查找。')
    images = value.get('images')
    if not isinstance(images, list) or not 1 <= len(images) <= MAX_IMAGES:
        raise ValueError(f'图文作品必须包含 1 至 {MAX_IMAGES} 张有序图片。')
    seconds = value.get('slide_seconds', DEFAULT_SLIDE_SECONDS)
    if type(seconds) not in (int, float) or not math.isfinite(seconds) or not .5 <= seconds <= 30:
        raise ValueError('每张图片的展示时长必须为 0.5 至 30 秒。')
    title = value.get('title', '')
    if not isinstance(title, str) or len(title) > 1024 or any(ord(c) < 32 and c not in '\n\t' for c in title):
        raise ValueError('图文标题无效。')
    result = {'version': 1, 'work_id': work_id, 'page_url': page, 'title': title,
              'images': [_asset(item, image=True) for item in images],
              'audio': _asset(value['audio']) if value.get('audio') is not None else None,
              'slide_seconds': float(seconds)}
    if len(json.dumps(result, ensure_ascii=False, allow_nan=False).encode('utf-8')) > MAX_PLAN_BYTES:
        raise ValueError('图文合成方案超出安全大小限制。')
    return result


def plan_fingerprint(value):
    plan = validate_plan(value)
    # 工作目录只保存摘要，不记录地址签名、Cookie 或认证头。
    identity = {'work_id': plan['work_id'], 'images': [item['url'] for item in plan['images']],
                'audio': plan['audio']['url'] if plan['audio'] else '', 'slide_seconds': plan['slide_seconds']}
    return hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def candidate_plan(candidate):
    if getattr(candidate, 'media_type', '') != IMAGE_POST_PROTOCOL:
        raise ValueError('不是图文合成候选。')
    return validate_plan(getattr(candidate, 'metadata', {}).get('image_post'),
                         expected_work_id=getattr(candidate, 'metadata', {}).get('video_id', ''),
                         expected_page_url=candidate.url)


def with_slide_seconds(value, seconds):
    plan = deepcopy(validate_plan(value))
    plan['slide_seconds'] = seconds
    return validate_plan(plan)
