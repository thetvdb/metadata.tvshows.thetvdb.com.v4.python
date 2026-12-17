"""The API's answers, kept a while and in number, and the login, kept while what it sends is"""
import json
import unittest
import unittest.mock as mock

from kodi_stubs import AddonTest


class TestAnswers(AddonTest):
    def setUp(self):
        super().setUp()
        from resources.lib import tvdb
        self.tvdb = tvdb
        self.clock = [1000.0]
        patcher = mock.patch.object(tvdb, '_now', lambda: self.clock[0])
        patcher.start()
        self.addCleanup(patcher.stop)

    def details_requests(self):
        return len([p for p in self.api.api_requests() if '/series/100/extended' in p])

    def test_kept_a_while(self):
        self.resolved(self.call('getdetails', url='100'))
        self.clock[0] += 14 * 60
        self.resolved(self.call('getdetails', url='100'))
        self.assertEqual(self.details_requests(), 1)
        # A refresh a while later gets what TheTVDB has now
        self.clock[0] += 2 * 60
        self.resolved(self.call('getdetails', url='100'))
        self.assertEqual(self.details_requests(), 2)

    def test_kept_in_number(self):
        self.resolved(self.call('getdetails', url='100'))
        for n in range(self.tvdb.CACHE_SIZE):
            self.listed(self.call('find', title='Show {}'.format(n)))
        self.resolved(self.call('getdetails', url='100'))
        self.assertEqual(self.details_requests(), 2)

    def test_the_last_used_kept(self):
        self.resolved(self.call('getdetails', url='100'))
        for n in range(self.tvdb.CACHE_SIZE - 1):
            self.listed(self.call('find', title='Show {}'.format(n)))
            if n == self.tvdb.CACHE_SIZE // 2:
                self.resolved(self.call('getdetails', url='100'))
        self.listed(self.call('find', title='Show one more'))
        self.resolved(self.call('getdetails', url='100'))
        self.assertEqual(self.details_requests(), 1)

    def test_episodes_do_not_push_out_shows(self):
        self.resolved(self.call('getdetails', url='100'))
        self.listed(self.call('getepisodelist', url=json.dumps({'tvdb': '300'})))
        for episode in range(30000, 30000 + 3 * self.tvdb.EPISODE_CACHE_SIZE):
            self.resolved(self.call('getepisodedetails', url=str(episode)))
        self.resolved(self.call('getdetails', url='100'))
        self.listed(self.call('getepisodelist', url=json.dumps({'tvdb': '300'})))
        self.assertEqual(self.details_requests(), 1)
        self.assertEqual(len([p for p in self.api.api_requests() if '/series/300/' in p]), 2)


class TestLogin(AddonTest):
    def test_one_login(self):
        self.listed(self.call('find', title='Show One'))
        self.resolved(self.call('getdetails', url='100'))
        self.assertEqual(len(self.api.logins), 1)

    def test_one_uuid_for_the_calls(self):
        # A source set up before the add-on made a uuid has none in its path settings: the
        # add-on's own is made once, saved, and sent with the login
        self.listed(self.call('find', {'uuid': ''}, title='Show One'))
        made = self.kodi.addon_settings.get('uuid')
        self.assertTrue(made)
        self.resolved(self.call('getdetails', {'uuid': ''}, url='100'))
        self.assertEqual(self.kodi.addon_settings['uuid'], made)
        self.assertEqual(len(self.api.logins), 1)
        self.assertEqual(self.api.logins[0]['uuid'], made)

    def test_the_uuid_of_the_path_settings(self):
        self.listed(self.call('find', title='Show One'))
        self.assertNotIn('uuid', self.kodi.addon_settings)
        self.assertEqual(self.api.logins[0]['uuid'], 'test-uuid')

    def test_a_pin_given(self):
        self.listed(self.call('find', title='Show One'))
        self.resolved(self.call('getdetails', {'pin': '4321'}, url='100'))
        self.resolved(self.call('getepisodedetails', {'pin': '4321'}, url='10002'))
        self.assertEqual(len(self.api.logins), 2)
        self.assertNotIn('pin', self.api.logins[0])
        self.assertEqual(self.api.logins[1]['pin'], '4321')


if __name__ == '__main__':
    unittest.main()
