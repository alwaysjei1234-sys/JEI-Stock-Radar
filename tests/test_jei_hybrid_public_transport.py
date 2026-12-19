"""A proxy-required public transport must not weaken local-model isolation."""
import io
import os
import unittest
from unittest.mock import patch
from urllib.error import URLError
from urllib.request import ProxyHandler

import jei_local_ai_router as router
from tools import jei_hybrid_worker as worker


class PublicTransportTests(unittest.TestCase):
    def test_fixed_public_download_works_in_proxy_required_environment(self):
        body = b'{"latest_official_day":"2026-11-27","groups":{}}'
        def connect(*handlers):
            self.assertTrue(any(isinstance(h, router.NoRedirect) for h in handlers))
            isolated = any(isinstance(h, ProxyHandler) and h.proxies == {} for h in handlers)
            class Opener:
                def open(self, request, timeout):
                    if isolated:
                        raise URLError('synthetic direct DNS unavailable')
                    self_test.assertEqual(request.full_url, worker.PICKS_URL)
                    self_test.assertEqual(request.get_method(), 'GET')
                    self_test.assertIsNone(request.get_header('Authorization'))
                    self_test.assertEqual(timeout, 20)
                    return io.BytesIO(body)
            return Opener()
        self_test = self
        with patch.dict(os.environ, {'https_proxy': 'http://proxy.example.invalid:8080'}), \
             patch.object(worker, 'build_opener', side_effect=connect):
            self.assertEqual(worker.fetch_public_picks(), body)

    def test_local_model_probe_still_bypasses_environment_proxy_and_redirects(self):
        with patch.dict(os.environ, {'https_proxy': 'http://proxy.example.invalid:8080'}), \
             patch.object(router, 'build_opener') as opener:
            opener.return_value.open.side_effect = OSError('synthetic unavailable model')
            self.assertFalse(router.local_ready())
        self.assertTrue(opener.called)
        for call in opener.call_args_list:
            self.assertTrue(any(isinstance(h, ProxyHandler) and h.proxies == {} for h in call.args))
            self.assertTrue(any(isinstance(h, router.NoRedirect) for h in call.args))
