"""The details set through InfoTagVideo where Kodi has its setters (#44), with nothing deprecated
called on Kodi 22, and the same stored as the deprecated ListItem setters store on Kodi 19"""
import json
import unittest

from kodi_stubs import AddonTest

CALLS = (
    ('find', {}, {'title': 'Show One', 'year': '2001'}),
    ('NfoUrl', {}, {'nfo': '<tvshow><uniqueid type="tvdb">100</uniqueid></tvshow>'}),
    ('getdetails', {}, {'url': '100'}),
    ('getdetails', {'language': 'German'}, {'url': '100'}),
    ('getdetails', {}, {'url': '200'}),
    ('getepisodelist', {}, {'url': json.dumps({'tvdb': '100'})}),
    ('getepisodelist', {}, {'url': json.dumps({'tvdb': '200'})}),
    ('getepisodedetails', {}, {'url': '10001'}),
    ('getepisodedetails', {}, {'url': '10002'}),
    ('getepisodedetails', {'language': 'German'}, {'url': '10003'}),
    ('getepisodedetails', {}, {'url': '20002'}),
    ('getartwork', {}, {'id': '100'}),
)


def scan(test):
    """Every call above: what each gave Kodi, as Kodi stores it"""
    found = []
    for action, settings, params in CALLS:
        for result in test.call(action, settings, **params):
            if result[0] == 'dir':
                found.append(('dir', result[1], [(url, item.stored_as()) for url, item in result[2]]))
            elif result[0] == 'resolved':
                found.append(('resolved', result[1], result[2].stored_as()))
            else:
                raise result[1]
    return found


class Kodi22(AddonTest):
    kodi_version = 22

    def test_nothing_deprecated(self):
        scan(self)
        self.assertFalse(self.kodi.logged('deprecated'), self.kodi.log_text())

    def test_the_details_set(self):
        items = dict(self.listed(self.call('getepisodelist', url=json.dumps({'tvdb': '100'}))))
        item = items['10002']
        self.assertEqual(item.info, {'title': 'Episode 1x1', 'season': 1, 'episode': 1,
                                     'premiered': '2001-02-01', 'year': 2001,
                                     'aired': '2001-02-01'})
        self.assertEqual(item.date, '2001-02-01')
        item = self.resolved(self.call('getdetails', url='100'))
        self.assertEqual(item.info['genre'], ['Drama', 'Comedy'])
        self.assertEqual(item.fanart[0]['preview'], 'https://artworks.thetvdb.com/fanart_t.jpg')


class SameOnEveryKodi(unittest.TestCase):
    def test_kodi_19_20_and_22_store_the_same(self):
        stored = {}
        for version in (19, 21, 22):
            test = type('Kodi{}'.format(version), (AddonTest,),
                        {'kodi_version': version, 'runTest': lambda self: None})()
            test.setUp()
            try:
                stored[version] = scan(test)
                deprecated = test.kodi.logged('deprecated')
            finally:
                test.tearDown()
            if version == 19:
                self.assertFalse(deprecated)  # Kodi 19 deprecates none of them
        self.assertTrue(stored[22])
        self.assertEqual(stored[19], stored[22])
        self.assertEqual(stored[21], stored[22])


class Values(unittest.TestCase):
    """Values as setInfo() reads them: None, empty, a text for a list"""

    def test_set_details(self):
        import sys
        from kodi_stubs import ADDON_DIR, Kodi
        details = {'title': None, 'year': None, 'season': '', 'duration': 1800,
                   'studio': 'A / B', 'country': '', 'genre': ['Drama', None], 'mpaa': '',
                   'premiered': None, 'date': '2001-02-03'}
        stored = {}
        for version in (19, 22):
            kodi = Kodi(version)
            saved = {name: sys.modules.get(name) for name in ('xbmc', 'xbmcgui')}
            sys.modules.update(kodi.modules())
            sys.path.insert(0, ADDON_DIR)
            try:
                for name in [n for n in sys.modules if n == 'resources' or n.startswith('resources.')]:
                    del sys.modules[name]
                from resources.lib import infotag
                item = sys.modules['xbmcgui'].ListItem('x')
                infotag.set_details(item, dict(details))
                stored[version] = (item.info, item.date)
            finally:
                sys.path.remove(ADDON_DIR)
                for name, module in saved.items():
                    if module is None:
                        sys.modules.pop(name, None)
                    else:
                        sys.modules[name] = module
                for name in [n for n in sys.modules if n == 'resources' or n.startswith('resources.')]:
                    del sys.modules[name]
        self.assertEqual(stored[19], stored[22])
        self.assertEqual(stored[22][0], {'title': '', 'year': 0, 'season': 0, 'duration': 1800,
                                         'studio': ['A', 'B'], 'country': [],
                                         'genre': ['Drama', ''], 'mpaa': '', 'premiered': ''})


if __name__ == '__main__':
    unittest.main()
