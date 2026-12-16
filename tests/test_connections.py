"""The add-on's requests over real connections, to a local server answering as the stand-in API"""
import gzip
import http.server
import json
import socket
import ssl
import threading
import time
import unittest
import unittest.mock as mock

from kodi_stubs import AddonTest


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def setup(self):
        super().setup()
        self.server.connections += 1

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.answer('GET')

    def do_POST(self):
        self.answer('POST')

    def answer(self, method):
        server = self.server
        with server.lock:
            server.paths.append(self.path)
            server.at_once += 1
            server.most_at_once = max(server.most_at_once, server.at_once)
        try:
            self.answer_now(method)
        finally:
            with server.lock:
                server.at_once -= 1

    def answer_now(self, method):
        server = self.server
        length = int(self.headers.get('Content-Length') or 0)
        body = json.loads(self.rfile.read(length)) if length else None
        path = self.path
        time.sleep(server.delay)
        if any(part in path for part in server.stall):
            time.sleep(server.stall_for)
            self.close_connection = True
            return
        resets = [part for part in server.reset if part in path]
        if resets:
            server.reset.remove(resets[0])
            self.close_connection = True  # no answer
            return
        status, headers, payload = server.api.answer(
            method, server.api.base + path[len('/v4'):],
            {'Authorization': self.headers.get('Authorization', '')}, body)
        content = json.dumps(payload).encode('utf-8')
        if server.gzip:
            content = gzip.compress(content)
        bad = [part for part in server.bad_gzip if part in path]
        if bad:
            server.bad_gzip.remove(bad[0])
            content = gzip.compress(content)[:-8]  # cut short
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header('Content-Type', 'application/json')
        if server.gzip or bad:
            self.send_header('Content-Encoding', 'gzip')
        if server.stall_error_body and status >= 400:
            self.send_header('Content-Length', '100')
            self.end_headers()
            self.wfile.flush()
            time.sleep(server.stall_for)
            self.close_connection = True
            return
        self.send_header('Content-Length', str(len(content)))
        if server.close_each:
            self.send_header('Connection', 'close')
            self.close_connection = True
        self.end_headers()
        self.wfile.write(content)
        if server.drop_idle:
            # Closed while kept, without saying so
            self.close_connection = True


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, api):
        super().__init__(('127.0.0.1', 0), Handler)
        self.api = api
        self.connections = 0
        self.paths = []  # the requests' paths
        self.lock = threading.Lock()
        self.at_once = self.most_at_once = 0  # requests being answered
        self.delay = 0  # before each answer, in seconds
        self.stall, self.reset, self.bad_gzip = [], [], []
        self.stall_for = 2
        self.delay = 0
        self.stall_error_body = False
        self.gzip = False
        self.close_each = False
        self.drop_idle = False


class TestConnections(AddonTest):
    def setUp(self):
        super().setUp()
        for patch in self.patches:  # the requests go over the network
            patch.stop()
        self.patches = []
        self.server = Server(self.api)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.api.base = 'http://127.0.0.1:{}/v4'.format(self.server.server_address[1])
        from resources.lib import simple_requests, tvdb
        self.simple_requests = simple_requests
        self.addCleanup(simple_requests.SESSION.close)
        for name, value in (('BASE_URL', self.api.base), ('TIMEOUT', 0.5)):
            patcher = mock.patch.object(tvdb, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def scan(self):
        self.assertEqual(len(self.listed(self.call('find', title='Show One'))), 1)
        self.assertEqual(self.resolved(self.call('getdetails', url='100')).info['title'],
                         'Show One')
        self.assertEqual(len(self.listed(self.call('getepisodelist',
                                                   url=json.dumps({'tvdb': '100'})))), 5)
        # The last listed, then the one before it: nothing listed after them is left to fetch
        # with them, so each is a request on its own
        for episode in ('10005', '10004'):
            self.resolved(self.call('getepisodedetails', url=episode))

    def test_one_connection_for_the_calls(self):
        self.scan()
        self.assertEqual(self.server.connections, 1)
        self.assertEqual(self.kodi.waits, [])

    def test_gzip(self):
        self.server.gzip = True
        self.scan()
        self.assertEqual(self.server.connections, 1)

    def test_episodes_fetched_together(self):
        # The next ones listed with the one asked for, each on a connection of its own, kept
        self.listed(self.call('find', title='Show One'))
        self.listed(self.call('getepisodelist', url=json.dumps({'tvdb': '100'})))
        self.server.delay = 0.2
        asked = len(self.server.paths)
        self.resolved(self.call('getepisodedetails', url='10001'))
        self.assertEqual(len(self.server.paths) - asked, 4)
        self.assertEqual(self.server.most_at_once, 4)
        self.assertEqual(self.server.connections, 4)
        for episode in ('10002', '10003', '10004'):
            self.resolved(self.call('getepisodedetails', url=episode))
        self.assertEqual(len(self.server.paths) - asked, 4)
        self.resolved(self.call('getepisodedetails', url='10005'))
        self.assertEqual(len(self.server.paths) - asked, 5)
        self.assertEqual(self.server.connections, 4)
        self.assertEqual(self.kodi.waits, [])

    def test_a_body_cut_short_tried_again(self):
        self.server.bad_gzip = ['/series/100/extended']
        self.resolved(self.call('getdetails', url='100'))
        self.assertEqual(self.kodi.waits, [1])

    def test_a_404_keeps_the_connection(self):
        self.assertEqual([r[:2] for r in self.call('getdetails', url='999')],
                         [('resolved', False)])
        self.resolved(self.call('getdetails', url='100'))
        self.assertEqual(self.server.connections, 1)

    def test_a_server_that_closes_each(self):
        self.server.close_each = True
        self.scan()
        self.assertEqual(self.server.connections, 6)  # the login and 5 requests
        self.assertEqual(self.kodi.waits, [])

    def test_a_connection_closed_while_kept(self):
        self.server.drop_idle = True
        self.scan()
        # A new connection for each, and none of them a retry
        self.assertEqual(self.server.connections, 6)
        self.assertEqual(self.kodi.waits, [])

    def test_no_answer_on_a_kept_connection(self):
        # Closed by the server as it was kept: sent again on a new one, which isn't the retry
        self.server.reset = ['/series/100/extended']
        self.resolved(self.call('getdetails', url='100'))
        self.assertEqual(self.kodi.waits, [])
        self.assertEqual(self.server.connections, 2)

    def test_no_answer_on_a_new_connection_tried_again(self):
        self.server.reset = ['/series/100/extended', '/series/100/extended']
        self.resolved(self.call('getdetails', url='100'))
        self.assertEqual(self.kodi.waits, [1])

    def test_a_stall(self):
        self.server.stall = ['/series/100/extended']
        self.server.stall_for = 1.5
        started = time.monotonic()
        self.assertEqual([r[:2] for r in self.call('getdetails', url='100')],
                         [('resolved', False)])
        self.assertLess(time.monotonic() - started, 1.5 * 2)
        self.assertEqual(self.kodi.waits, [1])
        self.assertTrue(self.kodi.logged('timed out'), self.kodi.log_text())

    def test_an_error_whose_body_stalls(self):
        # The status comes with the headers, whatever the body does
        self.server.stall_error_body = True
        self.server.stall_for = 1.5
        results = self.call('getdetails', url='999')
        self.assertEqual([r[:2] for r in results], [('resolved', False)])
        self.assertTrue(self.kodi.logged('not found'))
        self.assertEqual(self.kodi.waits, [])
        self.server.stall_error_body = False
        self.resolved(self.call('getdetails', url='100'))

    def test_episodes_listed_with_their_details(self):
        # complete=1: each episode a request, once, four at a time, on as many connections, kept
        self.listed(self.call('find', title='Show One'))
        self.server.delay = 0.2
        asked = len(self.server.paths)
        items = self.listed(self.call('getepisodelist', url=json.dumps({'tvdb': '100'}),
                                      complete='1'))
        self.assertTrue(all(item.properties.get('video.complete') for _, item in items))
        # The list's page, then the 5 episodes, none fetched ahead as well
        self.assertEqual(len(self.server.paths) - asked, 6)
        self.assertEqual(self.server.most_at_once, 4)
        self.assertEqual(self.server.connections, 4)
        # The next list's episodes, asked for again, on the connections kept
        from resources.lib import tvdb
        tvdb.Client._instance.request.episode_cache = tvdb.Answers(tvdb.EPISODE_CACHE_SIZE)
        asked = len(self.server.paths)
        self.listed(self.call('getepisodelist', url=json.dumps({'tvdb': '100'}),
                              complete='1', seasons='1'))
        self.assertEqual(len(self.server.paths) - asked, 3)
        self.assertEqual(self.server.connections, 4)

    def test_a_proxy(self):
        sent = []
        with mock.patch.object(self.simple_requests.url_request, 'getproxies',
                               lambda: {'http': 'http://proxy.invalid:3128'}), \
                mock.patch.object(self.simple_requests.url_request, 'proxy_bypass',
                                  lambda host: False), \
                mock.patch.object(self.simple_requests, '_send_urlopen',
                                  lambda req, timeout, context: sent.append(req.full_url) or (
                                      404, self.simple_requests.Message(), req.full_url, b'')):
            self.simple_requests.SESSION._proxies = None
            self.simple_requests.get(self.api.base + '/series/100', timeout=1)
        self.simple_requests.SESSION._proxies = None
        self.assertEqual(sent, [self.api.base + '/series/100'])


class TestTls(unittest.TestCase):
    def test_certificates_verified(self):
        import importlib.util
        import os
        from kodi_stubs import ADDON_DIR
        spec = importlib.util.spec_from_file_location(
            'simple_requests_tls',
            os.path.join(ADDON_DIR, 'resources', 'lib', 'simple_requests.py'))
        simple_requests = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(simple_requests)
        context = simple_requests.Session()._context(True)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        self.assertEqual(simple_requests.Session()._context(False).verify_mode, ssl.CERT_NONE)

    def test_connect_time_limit(self):
        import importlib.util
        import os
        from kodi_stubs import ADDON_DIR
        spec = importlib.util.spec_from_file_location(
            'simple_requests_connect',
            os.path.join(ADDON_DIR, 'resources', 'lib', 'simple_requests.py'))
        simple_requests = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(simple_requests)
        listener = socket.socket()
        listener.bind(('127.0.0.1', 0))
        listener.listen(1)
        self.addCleanup(listener.close)
        timeouts = []
        real = socket.create_connection

        def create_connection(address, timeout=None, *args, **kwargs):
            timeouts.append(timeout)
            return real(address, timeout, *args, **kwargs)

        with mock.patch.object(simple_requests.http.client.socket, 'create_connection',
                               create_connection):
            conn = simple_requests.Session()._new_connection(
                'http', '127.0.0.1', listener.getsockname()[1], 15, True)
        self.addCleanup(conn.close)
        self.assertEqual(timeouts, [simple_requests.CONNECT_TIMEOUT])
        self.assertEqual(conn.sock.gettimeout(), 15)


if __name__ == '__main__':
    unittest.main()
