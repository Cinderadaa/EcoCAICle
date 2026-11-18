"""Mocked ASGI tests: no Torch/Ultralytics import, weight loading, or inference."""
import asyncio
import io
import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import MAX_BODY_BYTES, Settings, create_app, detection_metadata


def box(confidence=0.75, coords=(1, 2, 9, 7)):
    return SimpleNamespace(conf=[confidence], xyxy=[list(coords)])


def results(*boxes):
    return [SimpleNamespace(boxes=list(boxes))]


def image_bytes(fmt='JPEG'):
    buffer = io.BytesIO()
    with Image.new('RGB', (12, 10), 'white') as image:
        image.save(buffer, format=fmt)
    return buffer.getvalue()


async def asgi_request(app, method, path, body=b'', content_type=None, extra_headers=(), chunks=None):
    headers = list(extra_headers)
    if content_type:
        headers.append((b'content-type', content_type.encode()))
    chunks = list(chunks) if chunks is not None else [body]
    messages = []
    async def receive():
        if chunks:
            chunk = chunks.pop(0)
            return {'type': 'http.request', 'body': chunk, 'more_body': bool(chunks)}
        return {'type': 'http.disconnect'}
    async def send(message):
        messages.append(message)
    await app({'type': 'http', 'asgi': {'version': '3.0'}, 'http_version': '1.1',
               'method': method, 'scheme': 'http', 'path': path, 'raw_path': path.encode(),
               'query_string': b'', 'root_path': '', 'headers': headers,
               'client': ('127.0.0.1', 1234), 'server': ('test', 8002)}, receive, send)
    status = next(m['status'] for m in messages if m['type'] == 'http.response.start')
    payload = b''.join(m.get('body', b'') for m in messages if m['type'] == 'http.response.body')
    return status, json.loads(payload)


class DetectorTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.env = patch.dict(os.environ, {'YOLO_MODEL_PATH': '/models/best.pt',
                                          'YOLO_CONFIDENCE': '0.50', 'YOLO_DEVICE': 'cpu'})
        self.env.start()
        self.model = MagicMock()
        self.model.predict.return_value = results()
        self.loader = MagicMock(return_value=self.model)
        self.app = create_app(self.loader)
        self.lifecycle = self.app.router.lifespan_context(self.app)
        await self.lifecycle.__aenter__()

    async def asyncTearDown(self):
        await self.lifecycle.__aexit__(None, None, None)
        self.env.stop()

    async def detect(self, body=None, content_type='image/jpeg', **kwargs):
        return await asgi_request(self.app, 'POST', '/detect', image_bytes() if body is None else body,
                                  content_type, **kwargs)

    async def test_health_and_model_loaded_once(self):
        for _ in range(2):
            status, data = await asgi_request(self.app, 'GET', '/health')
            self.assertEqual(status, 200)
            self.assertEqual(data, {'status': 'ok', 'model_loaded': True, 'device': 'cpu'})
            await self.detect()
        self.loader.assert_called_once_with(Settings())
        self.assertEqual(self.model.predict.call_count, 2)

    async def test_zero_detections(self):
        status, data = await self.detect()
        self.assertEqual(status, 200)
        self.assertEqual(data['detection_count'], 0)
        self.assertIsNone(data['highest_confidence'])
        self.assertIsNone(data['selected_box_xyxy'])
        self.assertFalse(data['one_object_eligible'])

    async def test_one_detection_at_threshold(self):
        self.model.predict.return_value = results(box(0.50))
        status, data = await self.detect()
        self.assertEqual(status, 200)
        self.assertTrue(data['one_object_eligible'])
        self.assertEqual(data['selected_box_xyxy'], [1, 2, 9, 7])
        self.assertEqual(data['highest_confidence'], 0.50)

    async def test_one_detection_below_eligibility_threshold(self):
        self.model.predict.return_value = results(box(0.49))
        _, data = await self.detect()
        self.assertFalse(data['one_object_eligible'])

    async def test_multiple_detections_select_highest_not_eligible(self):
        self.model.predict.return_value = results(box(0.60), box(0.95, (2, 3, 8, 9)))
        _, data = await self.detect()
        self.assertEqual(data['detection_count'], 2)
        self.assertFalse(data['one_object_eligible'])
        self.assertEqual(data['selected_box_xyxy'], [2, 3, 8, 9])
        self.assertEqual(data['highest_confidence'], 0.95)

    async def test_box_clipped_to_image_edges(self):
        self.model.predict.return_value = results(box(0.8, (-5, -8, 30, 22)))
        _, data = await self.detect()
        self.assertEqual(data['selected_box_xyxy'], [0, 0, 12, 10])

    async def test_png_accepted_and_no_save_flags(self):
        status, data = await self.detect(image_bytes('PNG'), 'image/png')
        self.assertEqual(status, 200)
        self.assertEqual((data['image_width'], data['image_height']), (12, 10))
        args = self.model.predict.call_args.kwargs
        self.assertEqual(args['source'].size, (12, 10))
        self.assertEqual(args['device'], 'cpu')
        for key in ['save', 'save_txt', 'save_crop', 'save_conf', 'show', 'verbose', 'augment']:
            self.assertFalse(args[key])

    async def test_unsupported_content_type(self):
        status, _ = await self.detect(content_type='application/octet-stream')
        self.assertEqual(status, 415)
        self.model.predict.assert_not_called()

    async def test_mismatched_format(self):
        status, _ = await self.detect(image_bytes('PNG'), 'image/jpeg')
        self.assertEqual(status, 415)
        self.model.predict.assert_not_called()

    async def test_empty_body(self):
        status, _ = await self.detect(b'')
        self.assertEqual(status, 400)
        self.model.predict.assert_not_called()

    async def test_corrupt_image(self):
        status, _ = await self.detect(b'not an image')
        self.assertEqual(status, 400)
        self.model.predict.assert_not_called()

    async def test_oversized_content_length(self):
        status, _ = await self.detect(extra_headers=[(b'content-length', str(MAX_BODY_BYTES+1).encode())])
        self.assertEqual(status, 413)
        self.model.predict.assert_not_called()

    async def test_chunked_body_limit(self):
        with patch('app.MAX_BODY_BYTES', 5):
            status, _ = await self.detect(chunks=[b'123', b'456'])
        self.assertEqual(status, 413)
        self.model.predict.assert_not_called()

    async def test_pixel_limit(self):
        with patch('app.MAX_IMAGE_PIXELS', 100):
            status, _ = await self.detect()
        self.assertEqual(status, 413)
        self.model.predict.assert_not_called()

    async def test_inference_failure_sanitized(self):
        self.model.predict.side_effect = RuntimeError('sensitive internal details')
        status, data = await self.detect()
        self.assertEqual(status, 503)
        self.assertNotIn('sensitive', json.dumps(data))

    async def test_malformed_result(self):
        self.model.predict.return_value = results(box(float('nan')))
        status, _ = await self.detect()
        self.assertEqual(status, 503)

    async def test_not_ready(self):
        self.app.state.model = None
        status, _ = await asgi_request(self.app, 'GET', '/health')
        self.assertEqual(status, 503)
        status, _ = await self.detect()
        self.assertEqual(status, 503)
        self.model.predict.assert_not_called()

    async def test_startup_failure_not_swallowed(self):
        loader = MagicMock(side_effect=RuntimeError('unreadable weights'))
        app = create_app(loader)
        with self.assertRaisesRegex(RuntimeError, 'unreadable weights'):
            async with app.router.lifespan_context(app):
                self.fail('Should not become ready')
        loader.assert_called_once()


class PersonRouteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.env = patch.dict(os.environ, {'YOLO_MODEL_PATH': '/models/best.pt',
                                          'YOLO_PERSON_MODEL_PATH': '/models/yolo11n.pt',
                                          'YOLO_CONFIDENCE': '0.50', 'YOLO_DEVICE': 'cpu'})
        self.env.start()
        self.model = MagicMock()
        self.model.predict.return_value = results()
        self.person_model = MagicMock()
        self.person_model.predict.return_value = results(box(0.8))
        self.app = create_app(MagicMock(return_value=self.model), MagicMock(return_value=self.person_model))
        self.lifecycle = self.app.router.lifespan_context(self.app)
        await self.lifecycle.__aenter__()

    async def asyncTearDown(self):
        await self.lifecycle.__aexit__(None, None, None)
        self.env.stop()

    async def test_person_route_filters_to_coco_person_class(self):
        status, data = await asgi_request(self.app, 'POST', '/detect-person', image_bytes(), 'image/jpeg')
        self.assertEqual(status, 200)
        self.assertEqual(data['detection_count'], 1)
        self.assertEqual(self.person_model.predict.call_args.kwargs['classes'], [0])
        self.assertEqual(self.model.predict.call_count, 0)

    async def test_waste_route_does_not_filter_classes(self):
        await asgi_request(self.app, 'POST', '/detect', image_bytes(), 'image/jpeg')
        self.assertIsNone(self.model.predict.call_args.kwargs['classes'])
        self.assertEqual(self.person_model.predict.call_count, 0)

    async def test_person_route_rejects_bad_content_type(self):
        status, _ = await asgi_request(self.app, 'POST', '/detect-person', image_bytes(), 'text/plain')
        self.assertEqual(status, 415)


class PersonRouteDisabledTests(unittest.IsolatedAsyncioTestCase):
    async def test_person_route_unavailable_when_not_configured(self):
        with patch.dict(os.environ, {'YOLO_MODEL_PATH': '/models/best.pt', 'YOLO_DEVICE': 'cpu'}, clear=True):
            person_loader = MagicMock()
            app = create_app(MagicMock(return_value=MagicMock()), person_loader)
            lifecycle = app.router.lifespan_context(app)
            await lifecycle.__aenter__()
            try:
                status, _ = await asgi_request(app, 'POST', '/detect-person', image_bytes(), 'image/jpeg')
                self.assertEqual(status, 503)
                person_loader.assert_not_called()
            finally:
                await lifecycle.__aexit__(None, None, None)


class SettingsTests(unittest.TestCase):
    def test_defaults(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(Settings.from_env(), Settings())

    def test_invalid_settings(self):
        for key, value in [('YOLO_CONFIDENCE', 'nan'), ('YOLO_CONFIDENCE', '-1'),
                           ('YOLO_CONFIDENCE', '1.1'), ('YOLO_CONFIDENCE', 'bad'),
                           ('YOLO_DEVICE', 'cuda:0')]:
            with self.subTest(key=key, value=value), patch.dict(os.environ, {key: value}, clear=True):
                with self.assertRaises(ValueError):
                    Settings.from_env()

    def test_null_boxes(self):
        data = detection_metadata([SimpleNamespace(boxes=None)], 10, 10)
        self.assertEqual(data['detection_count'], 0)
        self.assertFalse(data['one_object_eligible'])


if __name__ == '__main__':
    unittest.main()
