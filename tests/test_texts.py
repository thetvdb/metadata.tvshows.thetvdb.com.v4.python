"""A show's and an episode's name and overview: in the language, else English, else their own"""
import unittest

from kodi_stubs import AddonTest


class TestTexts(AddonTest):
    def test_episode_only_in_another_language(self):
        # Neither the language nor English: the episode's own, rather than no episode
        item = self.resolved(self.call('getepisodedetails', url='20001'))
        self.assertEqual(item.info['title'], 'Hamburger Steak')
        self.assertEqual(item.info['plot'], 'Hamburger Steak (jpn)')

    def test_episode_named_only_in_a_translation(self):
        item = self.resolved(self.call('getepisodedetails', url='20002'))
        self.assertEqual(item.info['title'], 'Instant Ramen')
        self.assertEqual(item.info['plot'], '')

    def test_episode_overview_in_english(self):
        item = self.resolved(self.call('getepisodedetails', {'language': 'French'}, url='10002'))
        self.assertEqual((item.info['title'], item.info['plot']), ('Episode 1x1', 'Plot 1x1.'))

    def test_show_only_in_its_own_language(self):
        item = self.resolved(self.call('getdetails', url='200'))
        self.assertEqual(item.info['title'], 'Kiki Series')
        self.assertEqual(item.info['plot'], 'Kiki (jpn)')

    def test_show_named_in_the_language_overview_in_english(self):
        item = self.resolved(self.call('getdetails', {'language': 'French'}, url='100'))
        self.assertEqual(item.info['title'], 'Série Un')
        self.assertEqual(item.info['plot'], 'Plot of show one.')

    def test_a_show_in_another_language_after(self):
        # The record kept from a call in German, then a call in English, which it hasn't
        item = self.resolved(self.call('getdetails', {'language': 'German'}, url='200'))
        self.assertEqual(item.info['title'], 'Kiki Reihe')
        item = self.resolved(self.call('getdetails', url='200'))
        self.assertEqual((item.info['title'], item.info['plot']), ('Kiki Series', 'Kiki (jpn)'))

    def test_an_alias_is_not_a_name(self):
        item = self.resolved(self.call('getdetails', url='100'))
        self.assertEqual(item.info['title'], 'Show One')

    def test_one_request_for_a_show(self):
        self.resolved(self.call('getdetails', {'language': 'German'}, url='100'))
        self.assertEqual(self.api.api_requests(), ['/v4/series/100/extended?meta=translations'])

    def test_one_request_for_an_episode(self):
        self.resolved(self.call('getepisodedetails', {'language': 'French'}, url='10002'))
        self.assertEqual(self.api.api_requests(),
                         ['/v4/episodes/10002/extended?meta=translations'])

    def test_art_of_a_show_already_asked_for(self):
        self.resolved(self.call('getdetails', url='100'))
        asked = len(self.api.requests)
        self.resolved(self.call('getartwork', id='100'))
        self.assertEqual(len(self.api.requests), asked)


if __name__ == '__main__':
    unittest.main()
