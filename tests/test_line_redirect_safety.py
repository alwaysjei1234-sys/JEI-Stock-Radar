"""Exercise urllib's real redirect processing without opening a socket."""
import io
import unittest
from email.message import Message
from unittest.mock import patch
from urllib.request import HTTPSHandler
from urllib.response import addinfourl

from scripts import send_line_brief as line


class LineRedirectSafetyTests(unittest.TestCase):
    def transport(self, code, target):
        requests = []
        def respond(handler, request):
            requests.append(request)
            headers = Message()
            if len(requests) == 1:
                headers['Location'] = target
                reply = addinfourl(io.BytesIO(b'SYNTHETIC_PRIVATE_REDIRECT'), headers,
                                   request.full_url, code)
                reply.msg = 'Redirect'
                return reply
            headers['x-line-request-id'] = 'not-a-line-acceptance'
            reply = addinfourl(io.BytesIO(b'{"type":"limited","value":200}'),
                               headers, request.full_url, 200)
            reply.msg = 'OK'
            return reply
        return requests, respond

    def test_push_rejects_redirect_without_forwarding_credentials_or_false_acceptance(self):
        for code in (301, 302, 303, 307, 308):
            for target in ('https://example.invalid/collect', '/other-endpoint'):
                with self.subTest(code=code, target=target):
                    requests, respond = self.transport(code, target)
                    receipt = {'delivery_confirmed': False}
                    with patch.object(line, 'quota_ok', return_value=True), \
                         patch.object(HTTPSHandler, 'https_open', respond), \
                         patch.object(line.urllib.request, '_opener', None), \
                         patch.object(line.time, 'sleep') as pause:
                        with self.assertRaises(RuntimeError) as raised:
                            line.push({'date': '2026-12-03'}, 'close',
                                      'SYNTHETIC_TOKEN', 'U' + 'a' * 32, receipt)
                    self.assertEqual(len(requests), 1)
                    self.assertEqual(requests[0].get_method(), 'POST')
                    self.assertEqual(requests[0].get_header('Authorization'), 'Bearer SYNTHETIC_TOKEN')
                    self.assertEqual((receipt['status'], receipt['http_status'], receipt['attempts']),
                                     ('failed', code, 1))
                    self.assertFalse(receipt['delivery_confirmed'])
                    self.assertNotIn('request_id', receipt)
                    for private in ('SYNTHETIC_TOKEN', 'SYNTHETIC_PRIVATE_REDIRECT', 'example.invalid'):
                        self.assertNotIn(private, str(raised.exception) + str(receipt))
                    pause.assert_not_called()

    def test_quota_rejects_redirect_instead_of_trusting_another_endpoint(self):
        requests, respond = self.transport(302, 'https://example.invalid/quota')
        with patch.object(HTTPSHandler, 'https_open', respond), \
             patch.object(line.urllib.request, '_opener', None), \
             patch.object(line.time, 'sleep') as pause:
            with self.assertRaises(RuntimeError):
                line.api_get('/v2/bot/message/quota', 'SYNTHETIC_TOKEN')
        self.assertEqual(len(requests), 1)
        pause.assert_not_called()
