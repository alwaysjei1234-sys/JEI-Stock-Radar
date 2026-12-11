"""Public brief HTTP faults, using loopback and synthetic bytes only."""
import http.server
import io
import json
import threading
import time
import unittest
from unittest.mock import patch
from scripts import build_daily_brief as b


class Response(io.BytesIO):
    def __init__(self, body, length=None):
        super().__init__(body)
        self.length = length

    def getheader(self, name):
        return self.length if name == 'Content-Length' else None


class BriefTransportTests(unittest.TestCase):
    def test_real_trickle_stops_before_complete_body_and_closes_connection(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                try:
                    for _ in range(30):
                        self.wfile.write(b'x')
                        self.wfile.flush()
                        time.sleep(.025)
                except (BrokenPipeError, ConnectionResetError): pass
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with patch.object(b, 'BRIEF_HTTP_SECONDS', .12, create=True):
                started = time.monotonic()
                with self.assertRaises(TimeoutError):
                    b.get_url('http://127.0.0.1:%d/' % server.server_port)
                self.assertLess(time.monotonic() - started, .6)
        finally:
            server.shutdown()
            server.server_close()

    def test_oversized_unknown_length_is_rejected_and_closed(self):
        response = Response(b'x' * 65)
        with patch.object(b, 'BRIEF_MAX_BYTES', 64, create=True), \
                patch.object(b.urllib.request, 'urlopen', return_value=response):
            with self.assertRaises(ValueError): b.get_url('https://example.com/public')
        self.assertTrue(response.closed)

    def test_incomplete_length_is_rejected_and_closed(self):
        response = Response(b'[]', length='10')
        with patch.object(b.urllib.request, 'urlopen', return_value=response):
            with self.assertRaises(ValueError): b.get_url('https://example.com/public')
        self.assertTrue(response.closed)

    def test_complete_utf8_body_survives_chunking(self):
        response = Response('台股公開資料'.encode())
        with patch.object(b.urllib.request, 'urlopen', return_value=response):
            self.assertEqual(b.get_url('https://example.com/public'), '台股公開資料')
        self.assertTrue(response.closed)

    def test_bad_news_body_does_not_abort_remaining_query_or_publish_partial(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        now = datetime(2026, 10, 16, 18, 10, tzinfo=ZoneInfo('Asia/Taipei'))
        rss = b'<rss><channel><item><title>Public title</title><link>https://example.com/public</link><pubDate>Fri, 16 Oct 2026 10:00:00 GMT</pubDate></item></channel></rss>'
        bad, good = Response(b'PARTIAL_PRIVATE_MARKER', length='9999'), Response(rss)
        with patch.object(b, 'BRIEF_MAX_BYTES', 1024, create=True), \
                patch.object(b.urllib.request, 'urlopen', side_effect=[bad, good]):
            headlines = b.fetch_news(now)
        self.assertEqual([x['title'] for x in headlines], ['Public title'])
        self.assertNotIn('PARTIAL_PRIVATE_MARKER', json.dumps(headlines))
        self.assertTrue(bad.closed and good.closed)


if __name__ == '__main__': unittest.main()
