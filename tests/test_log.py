"""The log, which users post for help, shows neither the API keys, a PIN nor the login's token"""
import json
import unittest
import unittest.mock as mock

from kodi_stubs import AddonTest

SECRETS = ('KEY-SECRET-123', 'PINKEY-SECRET-456', '4321', 'TOKEN-1')


class TestLog(AddonTest):
    def setUp(self):
        super().setUp()
        from resources.lib import tvdb
        for name, value in (('apikey', SECRETS[0]), ('apikey_with_pin', SECRETS[1])):
            patcher = mock.patch.object(tvdb, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def assert_no_secrets(self):
        text = self.kodi.log_text()
        for secret in SECRETS:
            self.assertNotIn(secret, text)

    def test_calls(self):
        settings = {'pin': SECRETS[2]}
        self.listed(self.call('find', settings, title='Show One'))
        self.resolved(self.call('getdetails', settings, url='100'))
        self.listed(self.call('getepisodelist', settings, url=json.dumps({'tvdb': '100'})))
        self.resolved(self.call('getepisodedetails', settings, url='10002'))
        self.assertEqual(self.api.logins[0]['pin'], SECRETS[2])
        self.assertTrue(self.kodi.logged('about to make request'))
        self.assertTrue(self.kodi.logged("'pin': '***'"), self.kodi.log_text())
        self.assert_no_secrets()

    def test_an_exception_dump(self):
        # The dump shows each frame's local variables: the settings, the request's headers
        self.api.faults = [['/series/100/extended', ['bug']]]
        results = self.call('getdetails', {'pin': SECRETS[2]}, url='100')
        self.assertEqual(results[-1][0], 'raised')
        self.assertTrue(self.kodi.logged('Unhandled exception'))
        self.assertTrue(self.kodi.logged('Bearer ***'), self.kodi.log_text())
        self.assert_no_secrets()

    def test_a_failure(self):
        self.api.faults = [['/series/100/extended', [503, 503]]]
        self.call('getdetails', {'pin': SECRETS[2]}, url='100')
        self.assert_no_secrets()


if __name__ == '__main__':
    unittest.main()
