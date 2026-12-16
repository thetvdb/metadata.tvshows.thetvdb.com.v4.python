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


if __name__ == '__main__':
    unittest.main()
