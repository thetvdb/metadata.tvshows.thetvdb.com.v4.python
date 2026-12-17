"""What Kodi 23's scanner (xbmc/xbmc#30426) asks of an episode list: only the seasons it names
(seasons=), and the episodes' details with it (complete=1)"""
import json
import unittest

from kodi_stubs import AddonTest

SHOW_100 = json.dumps({'tvdb': '100'})


class TestSeasons(AddonTest):
    def listed_urls(self, **params):
        return [url for url, _ in self.listed(self.call('getepisodelist', url=SHOW_100,
                                                        **params))]

    def test_the_seasons_named(self):
        self.assertEqual(self.listed_urls(seasons='1'), ['10002', '10003', '10004'])
        self.assertEqual(self.listed_urls(seasons='0,2'), ['10001', '10005'])

    def test_one_request_for_any_seasons(self):
        self.listed_urls(seasons='1')
        self.listed_urls(seasons='2')
        self.assertEqual([p for p in self.api.api_requests() if '/episodes/' in p],
                         ['/v4/series/100/episodes/default?page=0'])

    def test_seasons_the_show_has_not(self):
        self.assertEqual(len(self.listed_urls(seasons='7,8')), 5)
        self.assertTrue(self.kodi.logged('none of the seasons [7, 8]'))

    def test_all_seasons(self):
        self.assertEqual(len(self.listed_urls()), 5)
        self.assertEqual(len(self.listed_urls(seasons='')), 5)
        self.assertEqual(len(self.listed_urls(seasons='one')), 5)

    def test_fetched_ahead_in_the_seasons_listed(self):
        self.listed_urls(seasons='1')
        self.resolved(self.call('getepisodedetails', url='10003'))
        self.assertEqual(sorted(p for p in self.api.api_requests() if '/extended' in p), [
            '/v4/episodes/10003/extended?meta=translations',
            '/v4/episodes/10004/extended?meta=translations'])


class TestComplete(AddonTest):
    def list_complete(self, show=SHOW_100, settings=None, **params):
        return self.listed(self.call('getepisodelist', settings, url=show, complete='1',
                                     **params))

    def episode_requests(self):
        return [p for p in self.api.api_requests() if p.startswith('/v4/episodes/')]

    def test_the_details_with_the_list(self):
        items = self.list_complete()
        self.assertEqual([url for url, _ in items], ['10001', '10002', '10003', '10004', '10005'])
        for url, item in items:
            self.assertEqual(item.properties.get('video.complete'), 'true')
            # What getepisodedetails gives, with the list's season and episode
            details = self.resolved(self.call('getepisodedetails', url=url))
            info = dict(details.info)
            info.update(season=item.info['season'], episode=item.info['episode'])
            self.assertEqual(item.info, info)
            self.assertEqual((item.label, item.cast, item.unique_ids, item.default_id, item.art),
                             (details.label, details.cast, details.unique_ids,
                              details.default_id, details.art))
        _, item = items[1]
        self.assertEqual((item.info['season'], item.info['episode']), (1, 1))
        self.assertEqual(item.info['director'], ['Director D'])
        self.assertFalse(self.kodi.logged('deprecated'))

    def test_in_the_language(self):
        items = self.list_complete(settings={'language': 'German'})
        self.assertEqual(items[2][1].info['title'], 'Folge 1x2')
        self.assertEqual(items[2][1].info['plot'], 'Handlung 1x2.')

    def test_one_request_for_each_episode(self):
        self.list_complete()
        self.assertEqual(sorted(self.episode_requests()), [
            '/v4/episodes/{}/extended?meta=translations'.format(n) for n in range(10001, 10006)])

    def test_only_the_seasons_named(self):
        items = self.list_complete(seasons='1')
        self.assertEqual(len(items), 3)
        self.assertEqual(len(self.episode_requests()), 3)

    def test_an_episode_whose_details_fail_listed_without_them(self):
        self.api.faults = [['/episodes/10003', ['reset', 'reset']]]
        items = dict(self.list_complete())
        self.assertNotIn('video.complete', items['10003'].properties)
        self.assertEqual(items['10003'].info['title'], 'Episode 1x2')
        self.assertNotIn('plot', items['10003'].info)
        self.assertEqual(items['10002'].properties.get('video.complete'), 'true')
        self.assertTrue(self.kodi.logged('Episode 10003 listed without its details'))
        # Kodi asks for it on its own when it matches a file
        self.assertEqual(self.resolved(self.call('getepisodedetails', url='10003')).info['plot'],
                         'Plot 1x2.')

    def test_an_episode_not_found_listed_without_its_details(self):
        self.api.faults = [['/episodes/10004', [404]]]
        items = dict(self.list_complete())
        self.assertNotIn('video.complete', items['10004'].properties)
        self.assertEqual(len(items), 5)

    def test_without_complete(self):
        items = self.listed(self.call('getepisodelist', url=SHOW_100))
        self.assertEqual(self.episode_requests(), [])
        self.assertFalse(any('video.complete' in item.properties for _, item in items))

    def test_a_list_too_long(self):
        long_show = json.dumps({'tvdb': '300'})
        items = self.list_complete(long_show)
        self.assertEqual(len(items), 600)
        self.assertEqual(self.episode_requests(), [])
        self.assertTrue(self.kodi.logged('600 episodes listed without their details'))
        # A season of it isn't
        items = self.list_complete(long_show, seasons='2')
        self.assertEqual(len(items), 100)
        self.assertTrue(all(item.properties.get('video.complete') for _, item in items))

    def test_kodi_stopping(self):
        self.kodi.abort = True
        items = self.list_complete()
        self.assertEqual(self.episode_requests(), [])
        self.assertEqual(len(items), 5)

    def test_an_expired_login_while_fetching(self):
        self.listed(self.call('getepisodelist', url=SHOW_100))
        self.api.tokens.clear()  # a month later, in every thread at once
        items = self.list_complete()
        self.assertTrue(all(item.properties.get('video.complete') for _, item in items))
        self.assertEqual(len(self.api.logins), 2)


if __name__ == '__main__':
    unittest.main()
