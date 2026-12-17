"""getartwork and getdetails: the show's TVDB id taken from the unique ids Kodi passes, or found
from another site's, rather than another site's default id taken for TheTVDB's"""
import json
import unittest

from kodi_stubs import ART, AddonTest

POSTER = (ART + '/p-eng.jpg', 'poster', -1)


class TestArtworkIds(AddonTest):
    def art(self, default_id, unique_ids=None):
        params = {'id': default_id}
        if unique_ids is not None:
            params['uniqueIDs'] = json.dumps(unique_ids)
        return self.call('getartwork', **params)

    def series_asked_for(self):
        return [p.split('/')[3] for p in self.api.api_requests() if p.startswith('/v4/series/')]

    def test_the_tvdb_id_among_the_unique_ids(self):
        # The default id is TMDB's, as an nfo can make it
        item = self.resolved(self.art('1000', {'tmdb': '1000', 'tvdb': '100'}))
        self.assertIn(POSTER, item.art)
        self.assertEqual(self.series_asked_for(), ['100'])

    def test_found_by_the_imdb_id(self):
        item = self.resolved(self.art('tt0000100', {'imdb': 'tt0000100'}))
        self.assertIn(POSTER, item.art)
        self.assertIn('/v4/search/remoteid/tt0000100', self.api.api_requests())

    def test_found_by_the_tmdb_id(self):
        # The remote id search finds a movie too: only a series with that TMDB id is taken
        item = self.resolved(self.art('1000', {'tmdb': '1000'}))
        self.assertIn(POSTER, item.art)
        self.assertEqual(self.series_asked_for(), ['100'])

    def test_a_series_without_that_id_not_taken(self):
        results = self.art('4242', {'tmdb': '4242'})
        self.assertEqual([r[:2] for r in results], [('resolved', False)])
        self.assertNotIn('4242', self.series_asked_for())

    def test_no_id_that_leads_to_tvdb(self):
        results = self.art('5', {'anidb': '5'})
        self.assertEqual([r[:2] for r in results], [('resolved', False)])
        self.assertEqual(self.series_asked_for(), [])

    def test_an_imdb_default_id_without_the_unique_ids(self):
        # Kodi 22 passes the default id alone
        item = self.resolved(self.art('tt0000100'))
        self.assertIn(POSTER, item.art)

    def test_the_default_id_without_the_unique_ids(self):
        item = self.resolved(self.art('100'))
        self.assertIn(POSTER, item.art)
        self.assertEqual(self.series_asked_for(), ['100'])

    def test_the_search_fails(self):
        self.api.faults = [['/search/remoteid', [503, 503]]]
        results = self.art('tt0000100', {'imdb': 'tt0000100'})
        self.assertEqual([r[:2] for r in results], [('resolved', False)])


class TestDetailsByIds(AddonTest):
    """Kodi 22 and later ask for a refreshed show's details by the unique ids it has, with no url,
    and search for the show when they don't lead to it"""

    def details(self, unique_ids, url=''):
        return self.call('getdetails', url=url, uniqueIDs=json.dumps(unique_ids))

    def series_asked_for(self):
        return [p.split('/')[3] for p in self.api.api_requests() if p.startswith('/v4/series/')]

    def test_the_tvdb_id(self):
        item = self.resolved(self.details({'imdb': 'tt0000100', 'tvdb': '100'}))
        self.assertEqual(item.info['title'], 'Show One')
        self.assertEqual(self.series_asked_for(), ['100'])

    def test_found_by_the_imdb_id(self):
        item = self.resolved(self.details({'imdb': 'tt0000100'}))
        self.assertEqual(item.info['title'], 'Show One')

    def test_none_that_leads_to_tvdb(self):
        self.assertEqual([r[:2] for r in self.details({'anidb': '5'})], [('resolved', False)])
        self.assertEqual(self.series_asked_for(), [])
        self.assertTrue(self.kodi.logged('No TVDB id for the show'))

    def test_the_url_first(self):
        item = self.resolved(self.details({'tvdb': '300'}, url='100'))
        self.assertEqual(item.info['title'], 'Show One')


if __name__ == '__main__':
    unittest.main()
