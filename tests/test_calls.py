"""Each of Kodi's calls, answered by the stand-in API"""
import json
import unittest

from kodi_stubs import ART, AddonTest, actor


class TestSearch(AddonTest):
    def test_find(self):
        items = self.listed(self.call('find', title='Show One', year='2001'))
        self.assertEqual([(url, item.label) for url, item in items], [('100', 'Show One (2001)')])

    def test_find_without_the_year(self):
        items = self.listed(self.call('find', title='Show One', year='1990'))
        self.assertEqual([url for url, _ in items], ['100'])
        self.assertEqual(len([p for p in self.api.paths() if p.startswith('/v4/search')]), 2)

    def test_find_in_the_language(self):
        items = self.listed(self.call('find', {'language': 'German'}, title='Show One'))
        self.assertEqual([item.label for _, item in items], ['Serie Eins (2001)'])

    def test_find_nothing(self):
        results = self.call('find', title='No Such Show')
        self.assertEqual(self.listed(results), [])


class TestDetails(AddonTest):
    def test_details(self):
        item = self.resolved(self.call('getdetails', url='100'))
        info = item.info
        self.assertEqual(info['title'], 'Show One')
        self.assertEqual(info['tvshowtitle'], 'Show One')
        self.assertEqual(info['plot'], 'Plot of show one.')
        self.assertEqual(info['premiered'], '2001-02-03')
        self.assertEqual(info['year'], 2001)
        self.assertEqual(info['studio'], ['Network N'])
        self.assertEqual(info['genre'], ['Drama', 'Comedy'])
        self.assertEqual(info['country'], ['gbr'])
        self.assertEqual(info['status'], 'Ended')
        self.assertEqual(json.loads(info['episodeguide']),
                         {'tvdb': '100', 'imdb': 'tt0000100', 'tmdb': '1000'})
        self.assertEqual(item.unique_ids, {'tvdb': '100', 'imdb': 'tt0000100', 'tmdb': '1000'})
        self.assertEqual(item.default_id, 'tvdb')
        self.assertEqual(item.cast, [
            actor('Actor A', 'Role A', thumbnail=ART + '/banners/actors/a.jpg'),
            actor('Actor B', 'Role B', thumbnail=ART + '/banners/person/b.jpg')])

    def test_art(self):
        item = self.resolved(self.call('getdetails', url='100'))
        posters = [url for url, kind, season in item.art if kind == 'poster' and season == -1]
        # The language's first, then those without a language, then English, then the rest
        self.assertEqual(posters, [ART + '/p-eng.jpg', ART + '/p-none.jpg', ART + '/p-deu.jpg'])
        season_1 = [url for url, kind, season in item.art if season == 1]
        self.assertEqual(season_1, [ART + '/s1-0.jpg', ART + '/s1-1.jpg', ART + '/s1-2.jpg'])
        self.assertIn((ART + '/s2.jpg', 'poster', 2), item.art)
        self.assertIn((ART + '/banner.jpg', 'banner', -1), item.art)
        self.assertIn((ART + '/logo.png', 'clearlogo', -1), item.art)
        self.assertEqual(item.fanart, [{'image': ART + '/fanart.jpg',
                                        'preview': ART + '/fanart_t.jpg'}])

    def test_details_in_the_language(self):
        item = self.resolved(self.call('getdetails', {'language': 'German'}, url='100'))
        self.assertEqual(item.info['title'], 'Serie Eins')
        self.assertEqual(item.info['plot'], 'Handlung der Serie eins.')

    def test_artwork(self):
        item = self.resolved(self.call('getartwork', id='100'))
        self.assertIn((ART + '/p-eng.jpg', 'poster', -1), item.art)
        self.assertEqual(len(item.fanart), 1)


class TestEpisodes(AddonTest):
    def test_episode_list(self):
        items = self.listed(self.call('getepisodelist', url=json.dumps({'tvdb': '100'})))
        self.assertEqual([url for url, _ in items], ['10001', '10002', '10003', '10004', '10005'])
        url, item = items[1]
        self.assertEqual(item.info['title'], 'Episode 1x1')
        self.assertEqual((item.info['season'], item.info['episode']), (1, 1))
        self.assertEqual(item.info['aired'], '2001-02-01')

    def test_episode_list_of_a_bare_id(self):
        items = self.listed(self.call('getepisodelist', url='100'))
        self.assertEqual(len(items), 5)

    def test_episode_list_of_pages(self):
        items = self.listed(self.call('getepisodelist', url=json.dumps({'tvdb': '300'})))
        self.assertEqual(len(items), 600)
        self.assertEqual(len(set(url for url, _ in items)), 600)

    def test_episode_list_pages_asked_for(self):
        # The last page says it is: no request for a page after it
        self.listed(self.call('getepisodelist', url=json.dumps({'tvdb': '100'})))
        self.listed(self.call('getepisodelist', url=json.dumps({'tvdb': '300'})))
        self.assertEqual([p for p in self.api.api_requests() if '/episodes/' in p], [
            '/v4/series/100/episodes/default?page=0', '/v4/series/300/episodes/default?page=0',
            '/v4/series/300/episodes/default?page=1'])

    def test_episode_details(self):
        item = self.resolved(self.call('getepisodedetails', url='10002'))
        info = item.info
        self.assertEqual(info['title'], 'Episode 1x1')
        self.assertEqual(info['plot'], 'Plot 1x1.')
        self.assertEqual(info['aired'], '2001-02-01')
        self.assertEqual(info['duration'], 1800)
        self.assertEqual(info['writer'], ['Writer W'])
        self.assertEqual(info['director'], ['Director D'])
        self.assertEqual(info['tag'], ['Tag T'])
        self.assertEqual(item.cast, [actor('Guest G', thumbnail=ART + '/banners/g.jpg')])
        self.assertEqual(item.unique_ids['tvdb'], '10002')
        self.assertEqual(item.unique_ids['imdb'], 'tt0010002')
        self.assertIn('/banners/episodes/10002.jpg', [url for url, _, _ in item.art])

    def test_special_sorted_before_its_season(self):
        item = self.resolved(self.call('getepisodedetails', url='10001'))
        self.assertEqual((item.info['sortseason'], item.info['sortepisode']), (1, 0))

    def test_episode_details_in_the_language(self):
        item = self.resolved(self.call('getepisodedetails', {'language': 'German'}, url='10003'))
        self.assertEqual(item.info['title'], 'Folge 1x2')
        self.assertEqual(item.info['plot'], 'Handlung 1x2.')


class TestNfo(AddonTest):
    def test_nfo_unique_id(self):
        nfo = '<tvshow><title>x</title><uniqueid type="tvdb" default="true">100</uniqueid></tvshow>'
        items = self.listed(self.call('NfoUrl', nfo=nfo))
        self.assertEqual([url for url, _ in items], ['100'])
        self.assertEqual(items[0][1].unique_ids, {'tvdb': '100'})

    def test_nfo_url(self):
        items = self.listed(self.call('NfoUrl', nfo='https://thetvdb.com/?tab=series&id=100'))
        self.assertEqual([url for url, _ in items], ['100'])

    def test_nfo_series_url(self):
        # thetvdb.com/series/<slug>, looked up with the API rather than on the site's page
        items = self.listed(self.call('NfoUrl', nfo='https://www.thetvdb.com/series/show-one'))
        self.assertEqual([url for url, _ in items], ['100'])
        self.assertEqual(self.api.api_requests(), ['/v4/series/slug/show-one'])

    def test_nfo_series_url_with_an_id(self):
        # Nfo files have the series' id there too, whose page on the site is a 404
        for _ in range(2):
            items = self.listed(self.call('NfoUrl', nfo='https://thetvdb.com/series/300'))
            self.assertEqual([url for url, _ in items], ['300'])
        self.assertEqual(self.api.api_requests(), ['/v4/series/slug/300'])
        self.assertFalse([message for level, message in self.kodi.logs if level >= 3])

    def test_nfo_series_url_not_found(self):
        # Taken as it is, as before, and not found when Kodi asks for its details
        items = self.listed(self.call('NfoUrl', nfo='https://thetvdb.com/series/no-such-show'))
        self.assertEqual([url for url, _ in items], ['no-such-show'])
        self.assertTrue(self.kodi.logged('No series found by its slug no-such-show'))

    def test_episode_nfo(self):
        self.assertEqual(self.listed(self.call('NfoUrl', nfo='<episodedetails/>')), [])


if __name__ == '__main__':
    unittest.main()
