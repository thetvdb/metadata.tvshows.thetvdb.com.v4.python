"""Stand-ins for Kodi's python modules and for TheTVDB's API v4, to run the add-on's calls in a
test without Kodi or the network.

The stand-in API answers as the live one did when checked (2026-12-16): a translation a record
hasn't is a 404, `meta=translations` adds a record's translations to its extended record, an
episode list comes in pages of 500 whose last has `links.next` null, and every request but the
login needs the token the login gave.
"""
import email.message
import json
import os
import sys
import types
import unittest
import unittest.mock as mock
from urllib.parse import parse_qsl, urlencode, urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADDON_ID = 'metadata.tvshows.thetvdb.com.v4.python'
ADDON_DIR = os.path.join(ROOT, ADDON_ID)
PATH_SETTINGS = {'language': 'English', 'season_type': '1', 'gender': 'Other', 'year': 1900,
                 'pin': '', 'max_season_images': '3', 'uuid': 'test-uuid'}
KODI_MODULES = ('xbmc', 'xbmcgui', 'xbmcplugin', 'xbmcaddon')
ART = 'https://artworks.thetvdb.com'


# setInfo()'s keys the add-on uses, by how Kodi stores each (ListItem::setInfo, Kodi 22)
TEXT_KEYS = {'title', 'tvshowtitle', 'plot', 'plotoutline', 'episodeguide', 'mediatype',
             'premiered', 'aired', 'status', 'mpaa'}
NUMBER_KEYS = {'year', 'season', 'episode', 'duration', 'sortseason', 'sortepisode'}
LIST_KEYS = {'studio', 'genre', 'country', 'director', 'writer', 'tag'}
SETTERS = {'setTitle': 'title', 'setTvShowTitle': 'tvshowtitle', 'setPlot': 'plot',
           'setPlotOutline': 'plotoutline', 'setEpisodeGuide': 'episodeguide',
           'setMediaType': 'mediatype', 'setPremiered': 'premiered', 'setFirstAired': 'aired',
           'setTvShowStatus': 'status', 'setMpaa': 'mpaa', 'setYear': 'year',
           'setSeason': 'season', 'setEpisode': 'episode', 'setDuration': 'duration',
           'setSortSeason': 'sortseason', 'setSortEpisode': 'sortepisode',
           'setStudios': 'studio', 'setGenres': 'genre', 'setCountries': 'country',
           'setDirectors': 'director', 'setWriters': 'writer', 'setTags': 'tag'}


def stored(key, value):
    """A setInfo() value as Kodi stores it: a text, None as empty; a number, as strtol() reads
    it; a list, of texts, a text split at the default videoItemSeparator " / " """
    if key in NUMBER_KEYS:
        return int(str(value)) if value not in (None, '') else 0
    if key in LIST_KEYS:
        if isinstance(value, (list, tuple)):
            return ['' if item is None else str(item) for item in value]
        return str(value).split(' / ') if value else []
    return '' if value is None else str(value)


def actor(name='', role='', order=-1, thumbnail=''):
    return {'name': name, 'role': role, 'order': order, 'thumbnail': thumbnail}


class Actor:
    """xbmc.Actor (Kodi 20 and later)"""

    def __init__(self, name='', role='', order=-1, thumbnail=''):
        self.stored = actor(name, role, order, thumbnail)


class VideoInfoTag:
    """A list item's InfoTagVideo. Its setters store what ListItem's deprecated ones do. Kodi 19's
    has none of them, Kodi 20's and 21's no setAvailableFanart()."""

    def __init__(self, item):
        self._item = item

    def __getattr__(self, name):
        kodi = self._item.kodi
        if name in SETTERS and kodi.version >= 20:
            key = SETTERS[name]
            return lambda value: self._item.info.__setitem__(key, stored(key, value))
        if name == 'setCast' and kodi.version >= 20:
            return lambda actors: setattr(self._item, 'cast', [a.stored for a in actors])
        if name == 'setUniqueIDs' and kodi.version >= 20:
            def set_unique_ids(values, defaultuniqueid=''):
                assert all(isinstance(v, str) for v in values.values()), values  # no coercion
                self._item.unique_ids, self._item.default_id = dict(values), defaultuniqueid
            return set_unique_ids
        if name == 'addAvailableArtwork' and kodi.version >= 20:
            return lambda url, arttype='', preview='', referrer='', cache='', post=False, \
                isgz=False, season=-1: self._item.art.append((url, arttype, season))
        if name == 'setAvailableFanart' and kodi.version >= 22:
            return lambda images: setattr(self._item, 'fanart', list(images))
        raise AttributeError(name)


class ListItem:
    """What the add-on set on a list item, as Kodi stores it. Kodi's deprecated setters log
    their warning, as Kodi 22 does (setAvailableFanart's since Kodi 22, the others since 20)."""
    kodi = None  # set by Kodi.modules()

    def __init__(self, label='', label2='', path='', offscreen=False):
        self.label = label
        self.info = {}
        self.date = None
        self.cast = None
        self.unique_ids = None
        self.default_id = None
        self.art = []  # (url, art type, season)
        self.fanart = None
        self.properties = {}

    def _deprecated(self, name, since=20):
        if self.kodi.version >= since:
            self.kodi.logs.append((2, 'ListItem.{}() is deprecated'.format(name)))

    def getVideoInfoTag(self):
        return VideoInfoTag(self)

    def setDateTime(self, date_time):
        self.date = date_time

    def setInfo(self, type, infoLabels):
        if any(key != 'date' for key in infoLabels):
            self._deprecated('setInfo')
        for key, value in infoLabels.items():
            if key == 'date':
                self.date = value
            else:
                assert key in TEXT_KEYS | NUMBER_KEYS | LIST_KEYS, key
                self.info[key] = stored(key, value)

    def setCast(self, actors):
        self._deprecated('setCast')
        self.cast = [actor(a.get('name', ''), a.get('role', ''), int(a.get('order', -1)),
                           a.get('thumbnail', '')) for a in actors]

    def setUniqueIDs(self, values, defaultrating=''):
        self._deprecated('setUniqueIDs')
        self.unique_ids = {kind: str(value) for kind, value in values.items()}
        self.default_id = defaultrating

    def addAvailableArtwork(self, url, art_type='', preview='', referrer='', cache='',
                            post=False, isgz=False, season=-1):
        self._deprecated('addAvailableArtwork')
        self.art.append((url, art_type, season))

    def setAvailableFanart(self, images):
        self._deprecated('setAvailableFanart', since=22)
        self.fanart = list(images)

    def setProperty(self, key, value):
        self.properties[key] = value

    def getLabel(self):
        return self.label

    def stored_as(self):
        """All the item has, for comparing items"""
        return (self.label, self.info, self.date, self.cast, self.unique_ids, self.default_id,
                self.art, self.fanart, self.properties)


class Kodi:
    """Kodi's modules, stood in for, and what the add-on did with them"""

    def __init__(self, version=22):
        self.version = version  # Kodi's major version, for its python API
        self.logs = []  # (level, message)
        self.results = []  # ('dir', succeeded, [(url, item)]), ('resolved', succeeded, item)
        self.items = {}
        self.waits = []  # the seconds of each Monitor.waitForAbort()
        self.abort = False
        self.addon_settings = {'language': 'English'}

    def logged(self, text):
        return any(text in message for _, message in self.logs)

    def log_text(self):
        return '\n'.join(message for _, message in self.logs)

    def modules(self):
        kodi = self
        xbmc = types.ModuleType('xbmc')
        xbmc.LOGDEBUG, xbmc.LOGINFO, xbmc.LOGWARNING, xbmc.LOGERROR = 0, 1, 2, 3
        xbmc.log = lambda msg, level=0: kodi.logs.append((level, msg))
        xbmc.getInfoLabel = lambda label: 'test'
        if self.version >= 20:
            xbmc.Actor = Actor

        def wait_for_abort(timeout=0):
            kodi.waits.append(timeout)  # not waited
            return kodi.abort

        xbmc.Monitor = lambda: types.SimpleNamespace(waitForAbort=wait_for_abort,
                                                     abortRequested=lambda: kodi.abort)
        xbmcgui = types.ModuleType('xbmcgui')
        xbmcgui.ListItem = type('ListItem', (ListItem,), {'kodi': kodi})
        xbmcplugin = types.ModuleType('xbmcplugin')

        def end_of_directory(handle, succeeded=True, updateListing=False, cacheToDisc=True):
            kodi.results.append(('dir', succeeded, kodi.items.pop(handle, [])))

        def add_item(handle, url, listitem, isFolder=False, totalItems=0):
            kodi.items.setdefault(handle, []).append((url, listitem))
            return True

        def add_items(handle, items, totalItems=0):
            for url, listitem, _ in items:
                add_item(handle, url, listitem)
            return True

        xbmcplugin.endOfDirectory = end_of_directory
        xbmcplugin.addDirectoryItem = add_item
        xbmcplugin.addDirectoryItems = add_items
        xbmcplugin.setResolvedUrl = lambda handle, succeeded, listitem: kodi.results.append(
            ('resolved', succeeded, listitem))
        xbmcaddon = types.ModuleType('xbmcaddon')

        class Addon:
            def __init__(self, *args):
                pass

            def getAddonInfo(self, key):
                return {'id': ADDON_ID, 'version': '0.0.0', 'path': ADDON_DIR}.get(key, '')

            def getSetting(self, key):
                return str(kodi.addon_settings.get(key, ''))

            def setSetting(self, key, value):
                kodi.addon_settings[key] = value

        xbmcaddon.Addon = Addon
        return {module.__name__: module for module in (xbmc, xbmcgui, xbmcplugin, xbmcaddon)}


# ------------------------------------------------------------------------------ TheTVDB's API

def _texts(record, texts):
    """A record's translations: {language: (name, overview)}, either may be None"""
    record['nameTranslations'] = [lang for lang, (name, _) in texts.items() if name]
    record['overviewTranslations'] = [lang for lang, (_, plot) in texts.items() if plot]
    record['_texts'] = texts
    return record


def _episode(show_id, ep_id, season, number, texts, name, overview, **extra):
    record = {'id': ep_id, 'seriesId': show_id, 'name': name, 'overview': overview,
              'seasonNumber': season, 'number': number, 'absoluteNumber': 0,
              'aired': '2001-{:02d}-{:02d}'.format(season + 1, number), 'runtime': 30,
              'image': '/banners/episodes/{}.jpg'.format(ep_id), 'isMovie': 0}
    record.update(extra)
    return _texts(record, texts)


def _shows():
    """100 has seasons 0-2 in English, German and (names only) French; 200 is in Japanese and
    German, not English, and its episodes only in Japanese or (a name) English; 300 has 600
    episodes, two pages."""
    people = [
        {'peopleType': 'Actor', 'personName': 'Actor A', 'name': 'Role A',
         'image': '/banners/actors/a.jpg'},
        {'peopleType': 'Actor', 'personName': 'Actor B', 'name': 'Role B',
         'personImgURL': ART + '/banners/person/b.jpg'},
        {'peopleType': 'Director', 'personName': 'Director D', 'name': None},
        {'peopleType': 'Guest Star', 'personName': 'Guest G', 'name': 'Guest role'},
    ]
    art = [{'type': 2, 'image': ART + '/p-deu.jpg', 'thumbnail': '', 'language': 'deu',
            'score': 50},
           {'type': 2, 'image': ART + '/p-eng.jpg', 'thumbnail': '', 'language': 'eng',
            'score': 10},
           {'type': 2, 'image': ART + '/p-none.jpg', 'thumbnail': '', 'language': None,
            'score': 99},
           {'type': 1, 'image': ART + '/banner.jpg', 'thumbnail': '', 'language': 'eng',
            'score': 1},
           {'type': 3, 'image': ART + '/fanart.jpg', 'thumbnail': ART + '/fanart_t.jpg',
            'language': None, 'score': 1},
           {'type': 23, 'image': ART + '/logo.png', 'thumbnail': '', 'language': 'eng',
            'score': 1}]
    art += [{'type': 7, 'image': ART + '/s1-{}.jpg'.format(i), 'seasonId': 5001,
             'language': 'eng', 'score': 1} for i in range(4)]
    art.append({'type': 7, 'image': ART + '/s2.jpg', 'seasonId': 5002, 'language': 'eng',
                'score': 1})
    show100 = _texts({
        'id': 100, 'name': 'Show One', 'slug': 'show-one', 'overview': 'Plot of show one.',
        'firstAired': '2001-02-03', 'year': '2001', 'originalCountry': 'gbr',
        'originalLanguage': 'eng', 'status': {'name': 'Ended'},
        'genres': [{'name': 'Drama'}, {'name': 'Comedy'}],
        'companies': [{'name': 'Network N', 'primaryCompanyType': 1},
                      {'name': 'Prod P', 'primaryCompanyType': 2}],
        'remoteIds': [{'id': 'tt0000100', 'sourceName': 'IMDB'},
                      {'id': '1000', 'sourceName': 'TheMovieDB.com'},
                      {'id': '77', 'sourceName': 'TV.com'}],
        'characters': people, 'artworks': art,
        'seasons': [{'id': 5000 + n, 'number': n, 'type': {'id': 1}} for n in range(3)],
        '_aliases': [{'name': 'Show 1', 'language': 'eng', 'isAlias': True}],
    }, {'eng': ('Show One', 'Plot of show one.'),
        'deu': ('Serie Eins', 'Handlung der Serie eins.'),
        'fra': ('Série Un', None)})
    episode_people = [
        {'peopleType': 'Writer', 'personName': 'Writer W'},
        {'peopleType': 'Director', 'personName': 'Director D'},
        {'peopleType': 'Guest Star', 'personName': 'Guest G', 'image': '/banners/g.jpg'},
        {'peopleType': 'Actor', 'personName': 'Actor A', 'name': 'Role A'},
    ]
    episodes = []
    for ep_id, season, number in ((10001, 0, 1), (10002, 1, 1), (10003, 1, 2), (10004, 1, 3),
                                  (10005, 2, 1)):
        name = 'Episode {}x{}'.format(season, number)
        plot = 'Plot {}x{}.'.format(season, number)
        extra = {'characters': episode_people,
                 'contentRatings': [{'country': 'usa', 'name': 'TV-14'}],
                 'tagOptions': [{'name': 'Tag T'}],
                 'remoteIds': [{'id': 'tt{:07d}'.format(ep_id), 'sourceName': 'IMDB'}]}
        if season == 0:
            extra['airsBeforeSeason'] = 1
        episodes.append(_episode(100, ep_id, season, number, {
            'eng': (name, plot), 'deu': ('Folge {}x{}'.format(season, number),
                                         'Handlung {}x{}.'.format(season, number))},
            name, plot, **extra))
    show100['_episodes'] = episodes

    show200 = _texts({
        'id': 200, 'name': 'Kiki Series', 'slug': 'kiki-series', 'overview': 'Kiki (jpn)',
        'firstAired': '1999-11-14', 'year': '1999', 'originalLanguage': 'jpn',
        'remoteIds': [], 'characters': [], 'artworks': [], 'seasons': [], 'genres': [],
        'companies': [],
    }, {'jpn': ('Kiki Series', 'Kiki (jpn)'), 'deu': ('Kiki Reihe', 'Kiki (deu)')})
    show200['_episodes'] = [
        # Only in Japanese
        _episode(200, 20001, 1, 1, {'jpn': ('Hamburger Steak', 'Hamburger Steak (jpn)')},
                 'Hamburger Steak', 'Hamburger Steak (jpn)'),
        # No name of its own, an English one
        _episode(200, 20002, 1, 2, {'eng': ('Instant Ramen', None)}, None, None),
    ]

    show300 = _texts({
        'id': 300, 'name': 'Long Show', 'slug': 'long-show', 'overview': 'Long.',
        'firstAired': '1990-01-01', 'year': '1990', 'originalLanguage': 'eng',
        'remoteIds': [], 'characters': [], 'artworks': [], 'seasons': [], 'genres': [],
        'companies': [],
    }, {'eng': ('Long Show', 'Long.')})
    show300['_episodes'] = [
        _episode(300, 30000 + i, 1 + i // 100, 1 + i % 100,
                 {'eng': ('Long {}'.format(i), 'Long plot {}.'.format(i))},
                 'Long {}'.format(i), 'Long plot {}.'.format(i))
        for i in range(600)]
    return {show['id']: show for show in (show100, show200, show300)}


SEARCH = {
    'show one': [{'tvdb_id': '100', 'name': 'Show One', 'year': '2001',
                  'translations': {'eng': 'Show One', 'deu': 'Serie Eins'}}],
    'kiki': [{'tvdb_id': '200', 'name': 'Kiki Series', 'year': '1999',
              'translations': {'jpn': 'Kiki Series'}}],
}
REMOTE_IDS = {
    'tt0000100': [{'series': {'id': 100, 'name': 'Show One'}}],
    # A bare number can be any site's id: here a movie's too, as the live API gives for 2316
    '1000': [{'movie': {'id': 999, 'name': 'A Movie'}}, {'series': {'id': 100}}],
    '4242': [{'series': {'id': 300, 'name': 'Long Show'}}],  # not TMDB's 4242 (no remote id)
}


def _public(record, translations=False):
    result = {key: value for key, value in record.items() if not key.startswith('_')}
    if translations:
        texts = record['_texts']
        result['translations'] = {
            # An alias can come ahead of the translation of its language
            'nameTranslations': record.get('_aliases', [])
                                + [{'name': name, 'language': lang}
                                   for lang, (name, _) in texts.items() if name],
            'overviewTranslations': [{'overview': plot, 'language': lang}
                                     for lang, (_, plot) in texts.items() if plot],
            'aliases': None}
    return result


def _base(record):
    return {key: value for key, value in _public(record).items()
            if key not in ('characters', 'artworks', 'remoteIds', 'contentRatings',
                           'tagOptions', 'companies', 'genres')}


class Fault(Exception):
    """A fault the stand-in API raises in place of an answer, as the transport would"""


class TVDB:
    """TheTVDB's API v4, stood in for. `faults` makes requests fail: a list of
    [part of the URL, [outcome, ...]], each outcome used once, in order, by the requests whose
    URL has that part: an HTTP status, (status, headers), 'reset', or 'bug' (an exception)."""

    def __init__(self):
        self.shows = _shows()
        self.episodes = {ep['id']: ep for show in self.shows.values()
                         for ep in show['_episodes']}
        self.requests = []  # (method, path and query, headers)
        self.logins = []  # the login bodies
        self.tokens = set()
        self.faults = []
        self.timeouts = []  # each request's time limit
        self.base = 'https://api4.thetvdb.com/v4'

    def paths(self, method='GET'):
        return [path for m, path, _ in self.requests if m == method]

    def api_requests(self):
        """The requests but the logins"""
        return [path for m, path, _ in self.requests if not path.endswith('/login')]

    # simple_requests.get and .post, stood in for
    def get(self, url, params=None, headers=None, timeout=None, **kwargs):
        return self._request('GET', url, headers or {}, None, timeout)

    def post(self, url, params=None, data=None, headers=None, json=None, timeout=None,
             **kwargs):
        return self._request('POST' if json is not None or data is not None else 'GET', url,
                             headers or {}, json, timeout)

    def _request(self, method, url, headers, body, timeout):
        from resources.lib import simple_requests
        parts = urlsplit(url)
        self.requests.append((method, parts.path + ('?' + parts.query if parts.query else ''),
                              dict(headers)))
        self.timeouts.append(timeout)
        status, reply_headers, payload = self._fault(url)
        if status == 'reset':
            raise simple_requests.ConnectionError('Connection reset by peer', url)
        if status == 'bug':
            raise RuntimeError('a bug')
        if status is None:
            status, reply_headers, payload = self.answer(method, url, headers, body)
        response = simple_requests.Response()
        response.status_code = status
        response.url = url
        message = email.message.Message()
        for key, value in (reply_headers or {}).items():
            message[key] = value
        response.headers = message
        response.content = payload if isinstance(payload, bytes) else \
            json.dumps(payload).encode('utf-8')
        return response

    def _fault(self, url):
        """An outcome is a status, 'reset', (status, headers) or (status, headers, raw body)"""
        for part, outcomes in self.faults:
            if part in url and outcomes:
                outcome = outcomes.pop(0)
                failure = {'status': 'failure', 'message': 'fault', 'data': None}
                if isinstance(outcome, tuple):
                    return outcome[0], outcome[1], outcome[2] if len(outcome) > 2 else failure
                return outcome, {}, failure
        return None, None, None

    def answer(self, method, url, headers, body):
        parts = urlsplit(url)
        path = parts.path
        query = dict(parse_qsl(parts.query))
        assert url.startswith(self.base), url
        p = path[len(urlsplit(self.base).path):].strip('/').split('/')
        if p == ['login']:
            self.logins.append(body)
            token = 'TOKEN-{}'.format(len(self.logins))
            self.tokens.add(token)
            return 200, {}, {'status': 'success', 'data': {'token': token}}
        if headers.get('Authorization', '')[len('Bearer '):] not in self.tokens:
            return 401, {}, {'status': 'failure', 'message': 'Unauthorized', 'data': None}
        data, links = self._data(p, query)
        if data is None:
            return 404, {}, {'status': 'failure', 'message': 'NotFoundException: not found',
                             'data': None}
        reply = {'status': 'success', 'data': data}
        if links is not None:
            reply['links'] = links
        return 200, {}, reply

    def _data(self, p, query):
        meta = query.get('meta') == 'translations'
        if p == ['search']:
            results = SEARCH.get(query.get('query', '').lower(), [])
            if 'year' in query:
                results = [r for r in results if r['year'] == query['year']]
            return results, None
        if p[:2] == ['search', 'remoteid'] and len(p) == 3:
            return REMOTE_IDS.get(p[2], []), None
        if p[0] == 'series' and len(p) >= 2:
            if p[1] == 'slug' and len(p) == 3:
                # A series' id is taken for its slug too
                show = next((s for s in self.shows.values() if s['slug'] == p[2]), None) or \
                    (self.shows.get(int(p[2])) if p[2].isdigit() else None)
                return (_base(show) if show else None), None
            show = self.shows.get(int(p[1])) if p[1].isdigit() else None
            if show is None:
                return None, None
            if len(p) == 2:
                return _base(show), None
            if p[2:] == ['extended']:
                return _public(show, meta), None
            if p[2] == 'translations' and len(p) == 4:
                return self._translation(show, p[3]), None
            if p[2] == 'episodes' and len(p) == 4:
                return self._episode_page(show, int(query.get('page', 0)))
        if p[0] == 'episodes' and len(p) >= 2 and p[1].isdigit():
            episode = self.episodes.get(int(p[1]))
            if episode is None:
                return None, None
            if len(p) == 2:
                return _base(episode), None
            if p[2:] == ['extended']:
                return _public(episode, meta), None
            if p[2] == 'translations' and len(p) == 4:
                return self._translation(episode, p[3]), None
        return None, None

    @staticmethod
    def _translation(record, lang):
        if lang not in record['_texts']:
            return None
        name, plot = record['_texts'][lang]
        result = {'language': lang}
        if name:
            result['name'] = name
        if plot:
            result['overview'] = plot
        return result

    def _episode_page(self, show, page):
        episodes = show['_episodes'][page * 500:(page + 1) * 500]
        url = '{}/series/{}/episodes/default?page={{}}'.format(self.base, show['id'])
        more = (page + 1) * 500 < len(show['_episodes'])
        links = {'prev': url.format(page - 1) if page else None, 'self': url.format(page),
                 'next': url.format(page + 1) if more else None,
                 'total_items': len(show['_episodes']), 'page_size': 500}
        return {'series': _base(show), 'episodes': [_base(ep) for ep in episodes]}, links


class AddonTest(unittest.TestCase):
    """Runs the add-on's calls as Kodi makes them, against the stand-in API"""

    kodi_version = 22

    def setUp(self):
        self.saved_modules = {name: sys.modules.get(name) for name in KODI_MODULES}
        self.saved_path = list(sys.path)
        self.saved_argv = list(sys.argv)
        self._forget_addon()
        self.kodi = Kodi(self.kodi_version)
        self.api = TVDB()
        sys.modules.update(self.kodi.modules())
        sys.path.insert(0, ADDON_DIR)
        from resources.lib import simple_requests
        self.patches = [mock.patch.object(simple_requests, 'get', self.api.get),
                        mock.patch.object(simple_requests, 'post', self.api.post)]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        self._forget_addon()
        for name, module in self.saved_modules.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
        sys.path[:] = self.saved_path
        sys.argv[:] = self.saved_argv

    @staticmethod
    def _forget_addon():
        for name in list(sys.modules):
            if name == 'resources' or name.startswith('resources.'):
                del sys.modules[name]

    def call(self, action, settings=None, **params):
        """Runs one call; returns what it gave Kodi: [('dir', succeeded, items) or
        ('resolved', succeeded, item) or ('raised', exception)]"""
        path_settings = dict(PATH_SETTINGS, **(settings or {}))
        query = dict(action=action, pathSettings=json.dumps(path_settings), **params)
        sys.argv[:] = ['plugin://{}/'.format(ADDON_ID), '7', '?' + urlencode(query)]
        start = len(self.kodi.results)
        from resources.lib import actions, exception_logger
        try:
            with exception_logger.log_exception():
                actions.run()
        except Exception as exc:  # what Kodi would see as the script failing
            self.kodi.results.append(('raised', exc))
        return self.kodi.results[start:]

    def resolved(self, results):
        """The item of a details call, asserting it succeeded"""
        resolved = [r for r in results if r[0] == 'resolved']
        self.assertEqual(len(resolved), 1, results)
        self.assertTrue(resolved[0][1], results)
        return resolved[0][2]

    def listed(self, results):
        """The items of a listing call, asserting it succeeded"""
        listings = [r for r in results if r[0] == 'dir']
        self.assertEqual(len(listings), 1, results)
        self.assertTrue(listings[0][1], results)
        return listings[0][2]
