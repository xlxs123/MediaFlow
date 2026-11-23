import json
import unittest

from core.discovery_models import NetworkObservation
from core.douyin_image_post import DouyinImagePostResolver
from core.image_post import validate_plan, work_id_from_url
from core.request_context import RequestContext
from core.resolver_models import PageContext

ID = '1234567890123456789'
OTHER = '9876543210987654321'
PAGE = 'https://www.douyin.com/user/test?modal_id=' + ID


def post(work_id=ID):
    return {'aweme_id': work_id, 'desc': '图文顺序测试', 'images': [
        {'url_list': ['https://images.example.test/first.webp?sign=SYNTHETIC'], 'width': 720, 'height': 1280},
        {'url_list': ['https://images.example.test/second.jpg'], 'width': 1280, 'height': 720}],
        'music': {'play_url': {'url_list': ['https://music.example.test/audio.mp3']}, 'duration': 30}}


class DouyinImagePostTests(unittest.TestCase):
    def resolve(self, value, observations=()):
        return DouyinImagePostResolver().resolve(PageContext(PAGE, value, tuple(observations)))

    def test_target_id_and_order_exclude_preloaded_works(self):
        result = self.resolve({'aweme_list': [post(OTHER), post()]})
        self.assertTrue(result.success, result.diagnostics)
        candidate = result.candidates[0]
        plan = candidate.metadata['image_post']
        self.assertEqual(plan['work_id'], ID)
        self.assertTrue(plan['images'][0]['url'].endswith('first.webp?sign=SYNTHETIC'))
        self.assertTrue(plan['images'][1]['url'].endswith('second.jpg'))
        self.assertEqual(candidate.media_type, 'ImagePost')
        self.assertFalse(candidate.validated)
        self.assertFalse(candidate.metadata['resolver_verified'])
        self.assertIsNone(candidate.duration)

    def test_other_work_and_covers_never_become_current_album(self):
        self.assertFalse(self.resolve({'aweme_detail': post(OTHER)}).success)
        self.assertFalse(self.resolve({'aweme_id': ID, 'cover': post()['images'][0]}).success)

    def test_single_image_and_missing_music_are_supported(self):
        value = post(); value['images'] = value['images'][:1]; value.pop('music')
        result = self.resolve({'aweme_detail': value})
        self.assertTrue(result.success)
        self.assertIsNone(result.candidates[0].metadata['image_post']['audio'])

    def test_post_info_and_camelcase(self):
        result = self.resolve({'awemeDetail': {'awemeId': ID, 'desc': 'nested',
            'imagePostInfo': {'imageList': post()['images']}, 'musicInfo': post()['music']}})
        self.assertTrue(result.success, result.diagnostics)

    def test_conflicting_current_sequences_and_ids_fail_closed(self):
        altered = post(); altered['images'].reverse()
        self.assertFalse(self.resolve([post(), altered]).success)
        altered = post(); altered['awemeId'] = OTHER
        self.assertFalse(self.resolve(altered).success)
        self.assertEqual(work_id_from_url(PAGE + '&aweme_id=' + OTHER), '')

    def test_illegal_asset_and_invalid_duration_rejected(self):
        value = post(); value['images'][0]['url_list'] = ['file:///C:/private.jpg']
        self.assertFalse(self.resolve(value).success)
        plan = {'version': 1, 'work_id': ID, 'page_url': PAGE, 'images': [{'url': 'https://a.test/i'}],
                'slide_seconds': float('nan')}
        with self.assertRaises(ValueError):
            validate_plan(plan)

    def test_api_cookie_not_forwarded_to_unobserved_cdn(self):
        observation = NetworkObservation('api', RequestContext('https://www.douyin.com/aweme/v1/web/detail/',
            headers={'Cookie': 'synthetic-api-cookie', 'Authorization': 'Bearer synthetic-api', 'User-Agent': 'SyntheticUA'}),
            status=200, content_type='application/json', body=json.dumps(post()).encode(), body_complete=True)
        result = self.resolve(None, [observation])
        self.assertTrue(result.success)
        headers = result.candidates[0].metadata['image_post']['images'][0]['headers']
        self.assertNotIn('cookie', headers)
        self.assertNotIn('authorization', headers)
        self.assertNotIn('origin', headers)

    def test_exact_image_context_preserved_with_range_removed(self):
        image_url = post()['images'][0]['url_list'][0]
        observation = NetworkObservation('image', RequestContext(image_url,
            headers={'Cookie': 'synthetic-image-cookie', 'Range': 'bytes=0-100'}), status=200)
        result = self.resolve(post(), [observation])
        headers = result.candidates[0].metadata['image_post']['images'][0]['headers']
        self.assertEqual(headers['cookie'], 'synthetic-image-cookie')
        self.assertNotIn('range', headers)

    def test_dom_json_and_percent_encoded_render_data(self):
        from urllib.parse import quote
        result = DouyinImagePostResolver().resolve(PageContext(PAGE, dom_snapshot={'image_post_data': [post()]}))
        self.assertTrue(result.success)
        html = '<script id="RENDER_DATA">' + quote(json.dumps(post())) + '</script>'
        self.assertTrue(self.resolve(html).success)

    def test_excessive_nesting_rejected(self):
        value = post()
        for _ in range(40):
            value = {'nested': value}
        self.assertFalse(self.resolve(value).success)
