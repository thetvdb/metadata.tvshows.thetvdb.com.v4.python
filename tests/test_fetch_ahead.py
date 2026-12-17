"""An episode fetched with the next ones listed, for Kodi's next calls to find them kept"""
import json
import re
import unittest
import unittest.mock as mock

from kodi_stubs import AddonTest

SHOW_100 = json.dumps({'tvdb': '100'})  # episodes 10001 to 10005
LONG_SHOW = json.dumps({'tvdb': '300'})  # episodes 30000 to 30599
EPISODE = re.compile(r'^/v4/episodes/(\d+)/extended')


class TestFetchAhead(AddonTest):
    def setUp(self):
        super().setUp()
        from resources.lib import tvdb
        self.tvdb = tvdb
        self.clock = [1000.0]
        patcher = mock.patch.object(tvdb, '_now', lambda: self.clock[0])
        patcher.start()
        self.addCleanup(patcher.stop)

    def fetched(self):
        """The episodes requested, in no order: they are fetched together"""
        return sorted(int(m.group(1)) for m in map(EPISODE.match, self.api.api_requests()) if m)

    def details(self, episode, settings=None):
        return self.resolved(self.call('getepisodedetails', settings, url=str(episode)))

    def test_the_next_listed_fetched_with_it(self):
        self.listed(self.call('getepisodelist', url=SHOW_100))
        self.assertEqual(self.details(10001).info['title'], 'Episode 0x1')
        self.assertEqual(self.fetched(), [10001, 10002, 10003, 10004])
        for episode, title in ((10002, 'Episode 1x1'), (10003, 'Episode 1x2'),
                               (10004, 'Episode 1x3')):
            self.assertEqual(self.details(episode).info['title'], title)
        self.assertEqual(len(self.fetched()), 4)
        self.assertEqual(self.details(10005).info['title'], 'Episode 2x1')
        self.assertEqual(self.fetched(), [10001, 10002, 10003, 10004, 10005])

    def test_episodes_without_files_skipped(self):
        # Kodi asks only for the episodes it has files of
        self.listed(self.call('getepisodelist', url=LONG_SHOW))
        for episode in (30000, 30002, 30005):
            self.details(episode)
        self.assertEqual(self.fetched(), [30000, 30001, 30002, 30003,
                                          30005, 30006, 30007, 30008])

    def test_up_to_the_end_of_the_list(self):
        self.listed(self.call('getepisodelist', url=SHOW_100))
        self.details(10004)
        self.assertEqual(self.fetched(), [10004, 10005])

    def test_kept_ones_not_fetched_again(self):
        self.listed(self.call('getepisodelist', url=SHOW_100))
        self.details(10003)
        self.details(10002)  # the ones after it are kept
        self.assertEqual(self.fetched(), [10002, 10003, 10004, 10005])

    def test_one_not_listed_fetched_alone(self):
        self.details(10002)
        self.listed(self.call('getepisodelist', url=json.dumps({'tvdb': '200'})))
        self.details(10003)
        self.assertEqual(self.fetched(), [10002, 10003])

    def test_in_any_language(self):
        # The records kept have every translation
        self.listed(self.call('getepisodelist', url=SHOW_100))
        self.details(10001)
        self.assertEqual(self.details(10003, {'language': 'German'}).info['title'], 'Folge 1x2')
        self.assertEqual(len(self.fetched()), 4)

    def test_from_the_last_lists(self):
        self.listed(self.call('getepisodelist', url=SHOW_100))
        self.listed(self.call('getepisodelist', url=LONG_SHOW))
        self.details(10001)
        self.assertEqual(len(self.fetched()), 4)

    def test_not_after_a_while(self):
        self.listed(self.call('getepisodelist', url=SHOW_100))
        self.clock[0] += 16 * 60
        self.details(10001)
        self.assertEqual(self.fetched(), [10001])

    def test_one_that_fails_ahead_left_for_its_call(self):
        self.api.faults = [['/episodes/10003', ['reset', 'reset']]]
        self.listed(self.call('getepisodelist', url=SHOW_100))
        self.assertEqual(self.details(10002).info['title'], 'Episode 1x1')
        self.assertTrue(self.kodi.logged('Episode 10003 not fetched ahead'))
        self.assertEqual(self.details(10003).info['title'], 'Episode 1x2')
        self.assertEqual(self.fetched(), [10002, 10003, 10003, 10003, 10004, 10005])

    def test_one_not_found_ahead_left_for_its_call(self):
        self.api.faults = [['/episodes/10003', [404]]]
        self.listed(self.call('getepisodelist', url=SHOW_100))
        self.details(10002)
        self.assertEqual(self.details(10003).info['title'], 'Episode 1x2')
        self.assertEqual(self.fetched(), [10002, 10003, 10003, 10004, 10005])

    def test_the_one_asked_for_fails(self):
        self.api.faults = [['/episodes/10002', ['reset', 'reset']]]
        self.listed(self.call('getepisodelist', url=SHOW_100))
        self.assertEqual([r[:2] for r in self.call('getepisodedetails', url='10002')],
                         [('resolved', False)])
        # The others came
        self.details(10003)
        self.assertEqual(self.fetched(), [10002, 10002, 10003, 10004, 10005])

    def test_kodi_stopping(self):
        self.listed(self.call('getepisodelist', url=SHOW_100))
        self.kodi.abort = True
        self.details(10001)
        self.assertEqual(self.fetched(), [10001])

    def test_an_expired_login_while_fetching(self):
        self.listed(self.call('getepisodelist', url=SHOW_100))
        self.api.tokens.clear()  # a month later, in every thread at once
        self.details(10001)
        # One login more, which the requests that had the old login's 401 are sent again with
        self.assertEqual(len(self.api.logins), 2)
        fetched = self.fetched()
        self.assertEqual(sorted(set(fetched)), [10001, 10002, 10003, 10004])
        for episode in (10002, 10003, 10004):
            self.details(episode)
        self.assertEqual(self.fetched(), fetched)


if __name__ == '__main__':
    unittest.main()
