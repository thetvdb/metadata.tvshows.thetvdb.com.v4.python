import collections
import enum
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime

import xbmc

from resources.lib import simple_requests as requests
from resources.lib.constants import LANGUAGES_MAP
from resources.lib.utils import logger, ADDON

apikey = "%apikey%"
apikey_with_pin = "%apikey_with_pin%"

USER_AGENT = 'TheTVDB v.4 TV Scraper for Kodi'
BASE_URL = "https://api4.thetvdb.com/v4"
# A request's time limit, in seconds: Kodi waits on a scraper call without one
TIMEOUT = 15
_RETRY_PAUSE = 1
_MAX_RETRY_AFTER = 10
# How long, in seconds, and how many of the API's answers are kept. Kodi keeps the add-on's
# interpreter between calls (reuselanguageinvoker), so they were kept as long as Kodi ran: a
# refresh got what was fetched hours before, and a scan held every show and episode in memory.
CACHE_AGE = 15 * 60
CACHE_SIZE = 32  # shows' records, episode lists' pages and searches
EPISODE_CACHE_SIZE = 16  # episodes' records, asked for once a scan, apart so as not to push
#                          the shows out
_now = time.monotonic
# How many episodes' records are fetched at once: the one Kodi asks for and the next ones listed
FETCHERS = 4
LISTS_KEPT = 4  # the episode lists given whose order is kept


class Answers:
    """The API's last answers, each for CACHE_AGE after it came, the oldest dropped first when
    there are more than its size"""

    def __init__(self, size):
        self.size = size
        self._answers = collections.OrderedDict()  # url -> (when it came, answer)
        self._lock = threading.Lock()

    def get(self, url):
        with self._lock:
            kept = self._answers.get(url)
            if kept is None:
                return None
            if _now() - kept[0] > CACHE_AGE:
                del self._answers[url]
                return None
            self._answers.move_to_end(url)
            return kept[1]

    def put(self, url, answer):
        with self._lock:
            self._answers[url] = (_now(), answer)
            self._answers.move_to_end(url)
            while len(self._answers) > self.size:
                self._answers.popitem(last=False)


class Listed:
    """The order of the last episode lists given, each for CACHE_AGE. Kodi asks for the details
    of a show's episodes after its list, one at a time and nearly always in the list's order."""

    def __init__(self, size):
        self.size = size
        self._lists = collections.OrderedDict()  # show id -> (when, ids, {id: position})

    def put(self, show_id, ids):
        ids = [str(id) for id in ids]
        positions = {}
        for position, id in enumerate(ids):
            positions.setdefault(id, position)
        self._lists[str(show_id)] = (_now(), ids, positions)
        self._lists.move_to_end(str(show_id))
        while len(self._lists) > self.size:
            self._lists.popitem(last=False)

    def after(self, id, count):
        """The ids of the up to count episodes listed next after episode id, from the last list
        that has it"""
        for when, ids, positions in reversed(list(self._lists.values())):
            position = positions.get(str(id))
            if position is not None and _now() - when <= CACHE_AGE:
                return ids[position + 1:position + 1 + count]
        return []


class RequestFailed(Exception):
    """A request that still failed after its retry. Unlike a 404, it doesn't tell that what was
    asked for isn't there."""


def send(label, request):
    """The response to a request, made by calling request(), sent again once after a failure
    that may pass: no answer, a 5xx, a 429 (after the pause its Retry-After asks, within limits)
    or an answer that isn't JSON. Any other status is the answer, a 404 or 401 among them.

    Raises RequestFailed when the request still fails.
    """
    for attempt in (1, 2):
        pause = _RETRY_PAUSE
        try:
            response = request()
        except requests.ConnectionError as exc:
            reason = exc.message
        else:
            status = response.status_code
            if status == 429:
                reason = 'HTTP 429'
                pause = _retry_after(response.headers)
            elif status >= 500:
                reason = f'HTTP {status}'
            elif not response.ok:
                return response
            else:
                try:
                    response.json()
                    return response
                except ValueError:
                    reason = 'the answer is not JSON'
        if attempt == 1:
            logger.info(f'{label} failed, trying again: {reason}')
            if not xbmc.Monitor().waitForAbort(pause):
                continue
        logger.error(f'{label} failed: {reason}')
        raise RequestFailed(f'{label} failed: {reason}')


def _retry_after(headers):
    """Seconds a 429 asks to wait, between the usual pause and the cap. Retry-After is a number
    of seconds or an HTTP date (RFC 9110, 10.2.3)."""
    value = headers.get('Retry-After') if headers else None
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        try:
            seconds = parsedate_to_datetime(value).timestamp() - time.time()
        except (TypeError, ValueError, OverflowError, OSError):
            return _RETRY_PAUSE
    return min(_MAX_RETRY_AFTER, max(_RETRY_PAUSE, seconds))


class ArtworkType(enum.IntEnum):
    BANNER = 1
    POSTER = 2
    BACKGROUND = 3
    ICON = 5
    SEASONPOSTER = 7
    CLEARART = 22
    CLEARLOGO = 23


class SeasonType(enum.IntEnum):
    DEFAULT = 1
    ABSOLUTE = 2
    DVD = 3
    ALTERNATE = 4
    REGIONAL = 5
    ALTDVD = 6
    OFFICIAL = 7


class Auth:
    logger.debug("logging in")

    def __init__(self, url, apikey, pin="", **kwargs):
        loginInfo = {"apikey": apikey}
        if pin:
            loginInfo["pin"] = pin
            loginInfo["apikey"] = apikey_with_pin
        loginInfo.update(kwargs)
        logger.hide(loginInfo["apikey"], pin)
        logger.debug("body in auth call")
        logger.debug(loginInfo)
        headers = {
            'User-Agent': USER_AGENT,
            'Accept': 'application/json',
        }
        response = send('Login', lambda: requests.post(
            url, headers=headers, json=loginInfo, timeout=TIMEOUT))
        if not response.ok:
            logger.error(f'Login failed: HTTP {response.status_code}')
            raise RequestFailed(f'Login failed: HTTP {response.status_code}')
        self.token = response.json()['data']['token']
        logger.hide(self.token)

    def get_token(self):
        return self.token


class Request:
    def __init__(self, login):
        # Logs in and gives the token, when first needed and when it has expired
        self.login = login
        self.auth_token = None
        self._login_lock = threading.Lock()
        self.cache = Answers(CACHE_SIZE)
        self.episode_cache = Answers(EPISODE_CACHE_SIZE)

    def make_api_request(self, url, episode=False):
        return self._get_json(url, self.episode_cache if episode else self.cache)['data']

    def make_paged_request(self, url):
        """A page of a list: its data, and whether there is a next page"""
        answer = self._get_json(url, self.cache)
        return answer['data'], bool((answer.get('links') or {}).get('next'))

    def _get_json(self, url, cache):
        """The API's answer. Raises HTTPError for a 404, what was asked for not being there, and
        RequestFailed for a request that failed."""
        logger.debug(f"about to make request to url {url}")
        answer = cache.get(url)
        if answer:
            return answer
        token = None
        for expired in (False, True):
            token = self._token(stale=token if expired else None)
            headers = {
                'User-Agent': USER_AGENT,
                'Accept': 'application/json',
                'Authorization': f'Bearer {token}'
            }
            response = send(f'Request {url}', lambda: requests.get(
                url, headers=headers, timeout=TIMEOUT))
            if response.status_code != 401 or expired:
                break
            # A token lasts a month, and Kodi can keep the interpreter longer: log in again,
            # once
            logger.info('The login has expired, logging in again')
        if response.status_code == 404:
            response.raise_for_status()
        if not response.ok:
            logger.error(f'Request {url} failed: HTTP {response.status_code}')
            raise RequestFailed(f'Request {url} failed: HTTP {response.status_code}')
        answer = response.json()
        cache.put(url, answer)
        return answer

    def is_kept(self, url, episode=False):
        return (self.episode_cache if episode else self.cache).get(url) is not None

    def _token(self, stale=None):
        """The login's token: logged in for when there is none, or when the one there is is
        stale, which requests from several threads may each find"""
        with self._login_lock:
            if self.auth_token is None or self.auth_token == stale:
                self.auth_token = self.login()
            return self.auth_token


class Url:
    def __init__(self):
        self.base_url = BASE_URL

    def login_url(self):
        return "{}/login".format(self.base_url)

    def artwork_status_url(self):
        return "{}/artwork/statuses".format(self.base_url)

    def artwork_types_url(self):
        return "{}/artwork/types".format(self.base_url)

    def artwork_url(self, id, extended=False):
        url = "{}/artwork/{}".format(self.base_url, id)
        if extended:
            url = "{}/extended".format(url)
        return url

    def awards_url(self, page):
        if page < 0:
            page = 0
        url = "{}/awards?page={}".format(self.base_url, page)
        return url

    def award_url(self, id, extended=False):
        url = "{}/awards/{}".format(self.base_url, id)
        if extended:
            url = "{}/extended".format(url)
        return url

    def awards_categories_url(self):
        url = "{}/awards/categories".format(self.base_url)
        return url

    def award_category_url(self, id, extended=False):
        url = "{}/awards/categories/{}".format(self.base_url, id)
        if extended:
            url = "{}/extended".format(url)
        return url

    def content_ratings_url(self):
        url = "{}/content/ratings".format(self.base_url)
        return url

    def countries_url(self):
        url = "{}/countries".format(self.base_url)
        return url

    def companies_url(self, page=0):
        url = "{}/companies?page={}".format(self.base_url, page)
        return url

    def company_url(self, id):
        url = "{}/companies/{}".format(self.base_url, id)
        return url

    def all_series_url(self, page=0):
        url = "{}/series".format(self.base_url)
        return url

    def series_url(self, id, extended=False, translations=False):
        url = "{}/series/{}".format(self.base_url, id)
        if extended:
            url = "{}/extended".format(url)
            if translations:
                url = "{}?meta=translations".format(url)
        return url

    def movies_url(self, page=0):
        url = "{}/movies".format(self.base_url, id)
        return url

    def movie_url(self, id, extended=False):
        url = "{}/movies/{}".format(self.base_url, id)
        if extended:
            url = "{}/extended".format(url)
        return url

    def season_url(self, id, extended=False):
        url = "{}/seasons/{}".format(self.base_url, id)
        if extended:
            url = "{}/extended?meta=episodes".format(url)
        return url

    def episode_url(self, id, extended=False, translations=False):
        url = "{}/episodes/{}".format(self.base_url, id)
        if extended:
            url = "{}/extended".format(url)
            if translations:
                url = "{}?meta=translations".format(url)
        return url

    def episode_translation_url(self, id: int, language: str = "eng"):
        url = "{}/episodes/{}/translations/{}".format(
            self.base_url, id, language)
        return url

    def person_url(self, id, extended=False):
        url = "{}/people/{}".format(self.base_url, id)
        if extended:
            url = "{}/extended".format(url)
        return url

    def character_url(self, id):
        url = "{}/characters/{}".format(self.base_url, id)
        return url

    def people_types_url(self, id):
        url = "{}/people/types".format(self.base_url)
        return url

    def source_types_url(self):
        url = "{}/sources/types".format(self.base_url)
        return url

    def updates_url(self, since=0):
        url = "{}/updates?since={}".format(self.base_url, since)
        return url

    def tag_options_url(self):
        url = "{}/tags/options".format(self.base_url)
        return url

    def tag_option_url(self, id):
        url = "{}/tags/options/{}".format(self.base_url, id)
        return url

    def series_slug_url(self, slug):
        return "{}/series/slug/{}".format(self.base_url, urllib.parse.quote(str(slug), safe=''))

    def search_remote_id_url(self, remote_id):
        url = "{}/search/remoteid/{}".format(
            self.base_url, urllib.parse.quote(str(remote_id), safe=''))
        return url

    def search_url(self, query, filters):
        filters["query"] = query
        qs = urllib.parse.urlencode(filters)
        url = "{}/search?{}".format(self.base_url, qs)
        return url

    def series_translation_url(self, id: int, language="eng"):
        url = "{}/series/{}/translations/{}".format(
            self.base_url, id, language)
        return url

    def series_season_episodes_url(self, id: int, season_type_number: int = 1, page: int = 0):
        season_type = SeasonType(season_type_number).name.lower()
        url = "{}/series/{}/episodes/{}?page={}".format(
            self.base_url, id, season_type, page)
        return url


class TVDB:
    def __init__(self, apikey: str, pin="", **kwargs):
        self.url = Url()
        login_url = self.url.login_url()
        self.request = Request(lambda: Auth(login_url, apikey, pin, **kwargs).get_token())
        self.listed = Listed(LISTS_KEPT)

    def get_artwork_statuses(self) -> list:
        """Returns a list of artwork statuses"""
        url = self.url.artwork_status_url()
        return self.request.make_api_request(url)

    def get_artwork_types(self) -> list:
        """Returns a list of artwork types"""
        url = self.url.artwork_types_url()
        return self.request.make_api_request(url)

    def get_artwork(self, id: int) -> dict:
        """Returns an artwork dictionary"""
        url = self.url.artwork_url(id)
        return self.request.make_api_request(url)

    def get_artwork_extended(self, id: int) -> dict:
        """Returns an artwork extended dictionary"""
        url = self.url.artwork_url(id, True)
        return self.request.make_api_request(url)

    def get_all_awards(self, page=0) -> list:
        """Returns a list of awards"""
        url = self.url.awards_url(page)
        return self.request.make_api_request(url)

    def get_award(self, id: int) -> dict:
        """Returns an award dictionary"""
        url = self.url.award_url(id, False)
        return self.request.make_api_request(url)

    def get_award_extended(self, id: int) -> dict:
        """Returns an award extended dictionary"""
        url = self.url.award_url(id, True)
        return self.request.make_api_request(url)

    def get_all_award_categories(self) -> list:
        """Returns a list of award categories"""
        url = self.url.awards_categories_url()
        return self.request.make_api_request(url)

    def get_award_category(self, id: int) -> dict:
        """Returns an artwork category dictionary"""
        url = self.url.award_category_url(id, False)
        return self.request.make_api_request(url)

    def get_award_category_extended(self, id: int) -> dict:
        """Returns an award category extended dictionary"""
        url = self.url.award_category_url(id, True)
        return self.request.make_api_request(url)

    def get_content_ratings(self) -> list:
        """Returns a list of content ratings"""
        url = self.url.content_ratings_url()
        return self.request.make_api_request(url)

    def get_countries(self) -> list:
        """Returns a list of countries"""
        url = self.url.countries_url()
        return self.request.make_api_request(url)

    def get_all_companies(self, page=0) -> list:
        """Returns a list of companies"""
        url = self.url.companies_url(page)
        return self.request.make_api_request(url)

    def get_company(self, id: int) -> dict:
        """Returns a company dictionary"""
        url = self.url.company_url(id)
        return self.request.make_api_request(url)

    def get_all_series(self, page=0) -> list:
        """Returns a list of series"""
        url = self.url.all_series_url(page)
        return self.request.make_api_request(url)

    def get_series(self, id: int) -> dict:
        """Returns a series dictionary"""
        url = self.url.series_url(id, False)
        return self.request.make_api_request(url)

    def get_series_extended(self, id: int, translations=False) -> dict:
        """Returns an series extended dictionary, with its translations if asked"""
        url = self.url.series_url(id, True, translations)
        return self.request.make_api_request(url)

    def get_series_translation(self, id: int, lang: str) -> dict:
        """Returns a series translation dictionary"""
        url = self.url.series_translation_url(id, lang)
        return self.request.make_api_request(url)

    def get_all_movies(self, page=0) -> list:
        """Returns a list of movies"""
        url = self.url.movies_url(page)
        return self.request.make_api_request(url)

    def get_movie(self, id: int) -> dict:
        """Returns a movie dictionary"""
        url = self.url.movie_url(id, False)
        return self.request.make_api_request(url)

    def get_movie_extended(self, id: int) -> dict:
        """Returns a movie extended dictionary"""
        url = self.url.movie_url(id, True)
        return self.request.make_api_request(url)

    def get_movie_translation(self, lang: str) -> dict:
        """Returns a movie translation dictionary"""
        url = self.url.movie_translation_url(id, lang)
        return self.request.make_api_request(url)

    def get_season(self, id: int) -> dict:
        """Returns a season dictionary"""
        url = self.url.season_url(id, False)
        return self.request.make_api_request(url)

    def get_season_extended(self, id: int) -> dict:
        """Returns a season extended dictionary"""
        url = self.url.season_url(id, True)
        return self.request.make_api_request(url)

    def get_episode(self, id: int) -> dict:
        """Returns an episode dictionary"""
        url = self.url.episode_url(id, False)
        return self.request.make_api_request(url)

    def get_episode_translation(self, id: int, lang: str) -> dict:
        """Returns an episode translation dictionary"""
        url = self.url.episode_translation_url(id, lang)
        return self.request.make_api_request(url)

    def get_episode_extended(self, id: int, translations=False) -> dict:
        """Returns an episode extended dictionary, with its translations if asked"""
        url = self.url.episode_url(id, True, translations)
        return self.request.make_api_request(url, episode=True)

    def get_person(self, id: int) -> dict:
        """Returns a person dictionary"""
        url = self.url.person_url(id, False)
        return self.request.make_api_request(url)

    def get_person_extended(self, id: int) -> dict:
        """Returns a person extended dictionary"""
        url = self.url.person_url(id, True)
        return self.request.make_api_request(url)

    def get_character(self, id: int) -> dict:
        """Returns a character dictionary"""
        url = self.url.character_url(id)
        return self.request.make_api_request(url)

    def get_all_people_types(self) -> list:
        """Returns a list of people types"""
        url = self.url.people_types_url()
        return self.request.make_api_request(url)

    def get_all_sourcetypes(self) -> list:
        """Returns a list of sourcetypes"""
        url = self.url.source_types_url()
        return self.request.make_api_request(url)

    def get_updates(self, since: int) -> list:
        """Returns a list of updates"""
        url = self.url.updates_url(since)
        return self.request.make_api_request(url)

    def get_all_tag_options(self, page=0) -> list:
        """Returns a list of tag options"""
        url = self.url.tag_options_url()
        return self.request.make_api_request(url)

    def get_tag_option(self, id: int) -> dict:
        """Returns a tag option dictionary"""
        url = self.url.tag_option_url(id)
        return self.request.make_api_request(url)

    def search(self, query, **kwargs) -> list:
        """Returns a list of search results"""
        url = self.url.search_url(query, kwargs)
        return self.request.make_api_request(url)

    def get_series_season_episodes(self, id: int, season_type: int = 1):
        page = 0
        episodes = []
        while True:
            url = self.url.series_season_episodes_url(id, season_type, page)
            data, more = self.request.make_paged_request(url)
            res = (data or {}).get("episodes") or []
            episodes.extend(res)
            # The last page says so: no request for an empty page after it
            if not (more and res):
                break
            page += 1
        return episodes

    def get_series_details_api(self, id, settings=None) -> dict:
        settings = settings or {}
        # The translations come with the record, in the one request. A copy: the record kept
        # serves calls in other languages.
        series = dict(self.get_series_extended(id, translations=True))
        series["name"], series["overview"] = get_texts(series, get_language(settings))
        return series

    def find_series_by_slug(self, slug):
        """The TVDB id of the series at thetvdb.com/series/<slug>, or None. The API takes a
        series' id for its slug too, as nfo files have it."""
        try:
            series = self.request.make_api_request(self.url.series_slug_url(slug))
        except requests.HTTPError:
            logger.info(f'No series found by its slug {slug}')
            return None
        return str(series['id']) if series and series.get('id') else None

    def find_series_by_remote_id(self, remote_id, source_name):
        """The TVDB id of the series whose id on another site (source_name, such as "IMDB") is
        remote_id, or None. A bare number can be any site's, of a movie or a series: a series is
        taken only when its own record has that id for that site."""
        results = self.request.make_api_request(self.url.search_remote_id_url(remote_id))
        for result in results or ():
            series = result.get('series') if isinstance(result, dict) else None
            if not series or not series.get('id'):
                continue
            try:
                record = self.get_series_extended(series['id'], translations=True)
            except requests.HTTPError:
                continue
            for other in record.get('remoteIds') or ():
                if other.get('sourceName') == source_name and \
                        str(other.get('id')) == str(remote_id):
                    return str(series['id'])
        logger.info(f'No series found by its {source_name} id {remote_id}')
        return None

    def get_series_episodes_api(self, id, settings):
        season_type = get_season_type(settings)
        result = self.get_series_season_episodes(id, season_type)
        if not result:
            season_type_name = SeasonType(season_type).name.lower()
            logger.warning(
                f'No episodes returned for show {id}, season type "{season_type_name}"')
        return result

    def get_episode_details_api(self, id, settings, with_next=True):
        """An episode's details, fetched with the next ones listed unless with_next is False"""
        try:
            ep = dict(self._get_episode_with_next(id) if with_next else
                      self.get_episode_extended(id, translations=True))
        except requests.HTTPError as e:
            logger.warning(f'No episode found with id={id}. [error: {e}]')
            return None
        ep["name"], ep["overview"] = get_texts(ep, get_language(settings))
        return ep

    def _get_episode_with_next(self, id):
        """An episode's extended record. One not kept is fetched together with the next ones
        listed after it, up to FETCHERS in all, each on a connection of its own, for the calls
        that ask for them next to find them kept."""
        if self._episode_kept(id):
            return self.get_episode_extended(id, translations=True)
        ahead = [other for other in self.listed.after(id, FETCHERS - 1)
                 if not self._episode_kept(other)]
        if not ahead or xbmc.Monitor().abortRequested():
            return self.get_episode_extended(id, translations=True)
        with ThreadPoolExecutor(max_workers=len(ahead)) as pool:
            for other in ahead:
                pool.submit(self._fetch_episode_ahead, other)
            # Returns once the others are fetched too
            return self.get_episode_extended(id, translations=True)

    def _episode_kept(self, id):
        return self.request.is_kept(self.url.episode_url(id, True, True), episode=True)

    def _fetch_episode_ahead(self, id):
        try:
            self.get_episode_extended(id, translations=True)
        except (requests.HTTPError, RequestFailed) as exc:
            # Left for its own call, which asks again
            logger.debug(f'Episode {id} not fetched ahead: {exc}')

    def get_episodes_details_api(self, ids, settings):
        """Several episodes' details, as get_episode_details_api gives each, fetched FETCHERS at a
        time, each on its own: {id: details}. An episode whose details can't be had, or not
        before Kodi stops, is left out, and logged."""
        def fetch(id):
            if xbmc.Monitor().abortRequested():
                return id, None
            try:
                return id, self.get_episode_details_api(id, settings, with_next=False)
            except RequestFailed as exc:
                logger.info(f'Episode {id} listed without its details: {exc}')
                return id, None

        with ThreadPoolExecutor(max_workers=FETCHERS) as pool:
            return {id: ep for id, ep in pool.map(fetch, ids) if ep}


def get_texts(record, language):
    """A series' or episode's name and overview, each in the language, else in English, else the
    record's own, which are in its original language. The record is an extended one with its
    translations (meta=translations), among which an alias isn't a name."""
    translations = record.get('translations') or {}
    names = {}
    for translation in translations.get('nameTranslations') or ():
        if translation.get('name') and not translation.get('isAlias'):
            names.setdefault(translation.get('language'), translation['name'])
    overviews = {}
    for translation in translations.get('overviewTranslations') or ():
        if translation.get('overview'):
            overviews.setdefault(translation.get('language'), translation['overview'])
    name = names.get(language) or names.get('eng') or record.get('name') or ''
    overview = overviews.get(language) or overviews.get('eng') or record.get('overview') or ''
    return name, overview


def get_language(path_settings):
    language = path_settings.get('language')
    if language is None:
        language = ADDON.getSetting('language') or 'English'
    language_code = LANGUAGES_MAP.get(language, 'eng')
    return language_code


def get_season_type(settings):
    season_type_str = settings.get("season_type", "1")
    return int(season_type_str)


class Client(object):
    _instance = None
    _login = None

    def __new__(cls, settings=None):
        settings = settings or {}
        # Logged in again when what the login sends changes, a PIN given or changed, rather than
        # keep the first call's until Kodi restarts. Not for the uuid, which a call makes anew
        # when the path's settings haven't one.
        login = (settings.get("pin", ""), settings.get("gender", "Other"),
                 settings.get("year", ""))
        if cls._instance is None or cls._login != login:
            pin, gender, birth_year = login
            uuid = settings.get("uuid", "")
            cls._instance = TVDB(apikey, pin=pin, gender=gender,
                                 birthYear=birth_year, uuid=uuid)
            cls._login = login
        return cls._instance


def get_artworks_from_show(show: dict, language: str = 'eng'):

    def sorter(item):
        item_language = item.get('language')
        score = item.get('score') or 0
        if item_language == language:
            return 3, score
        if item_language is None:
            return 2, score
        if item_language == 'eng':
            return 1, score
        return 0, score

    artworks = show.get("artworks", [{}])
    seasons = show.get("seasons", [{}])
    banners = []
    posters = []
    fanarts = []
    icons = []
    cleararts = []
    clearlogos = []
    season_posters = []
    for art in artworks:
        art_type = art.get('type')
        if art_type == ArtworkType.BANNER:
            banners.append(art)
        elif art_type == ArtworkType.POSTER:
            posters.append(art)
        elif art_type == ArtworkType.BACKGROUND:
            fanarts.append(art)
        elif art_type == ArtworkType.ICON:
            icons.append(art)
        elif art_type == ArtworkType.CLEARART:
            cleararts.append(art)
        elif art_type == ArtworkType.CLEARLOGO:
            clearlogos.append(art)
        elif art_type == ArtworkType.SEASONPOSTER:
            season_id = art.get("seasonId", -1)
            season = next((season for season in seasons if season.get("id", -2) == season_id), None)
            if season:
                season_posters.append( (art.get("image", ""), season.get("number", 0) ) )

    banners.sort(key=sorter, reverse=True)
    posters.sort(key=sorter, reverse=True)
    fanarts.sort(key=sorter, reverse=True)
    artwork_dict = {
        'banner': banners,
        'poster': posters,
        'icon': icons,
        'clearart': cleararts,
        'clearlogo': clearlogos,

        'fanarts': fanarts,
        'season_posters': season_posters,
    }
    return artwork_dict
