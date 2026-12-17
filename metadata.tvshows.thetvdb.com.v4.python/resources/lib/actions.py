import json
import sys
import urllib.error
import urllib.parse
import urllib.request

import xbmcgui
import xbmcplugin

from .artwork import get_artworks
from .episodes import get_episode_details, get_series_episodes
from .nfo import get_show_id_from_nfo
from .series import get_series_details, search_series
from .simple_requests import HTTPError
from .tvdb import RequestFailed
from .utils import create_uuid, logger, ADDON

# The calls that give one item, with setResolvedUrl(), and nothing after it: endOfDirectory()
# would overwrite its success. The others list items, ended by endOfDirectory().
DETAILS_ACTIONS = ('getdetails', 'getepisodedetails', 'getartwork')


def run():
    handle = int(sys.argv[1])
    qs = sys.argv[2][1:]
    params = dict(urllib.parse.parse_qsl(qs))
    logger.debug("THE TVDB TV SHOWS SCRAPER V.4")
    logger.debug(params)

    _action = params.get("action", "")
    action = urllib.parse.unquote_plus(_action)
    _settings = params.get("pathSettings", "{}")
    settings = json.loads(_settings)
    _title = params.get("title", "")
    title = urllib.parse.unquote_plus(_title)
    year = params.get("year", None)

    # A source's path settings have a uuid only when it was set up after the add-on had made one.
    # The others take the add-on's own, made and saved once: setSetting() rewrites the settings
    # file each time.
    uuid = settings.get("uuid") or ADDON.getSetting("uuid")
    if not uuid:
        uuid = create_uuid()
        ADDON.setSetting("uuid", uuid)
    settings["uuid"] = uuid


    logger.debug("settings:")
    logger.debug(settings)
    listing = action.lower() not in DETAILS_ACTIONS
    try:
        made = _run_action(params, action, settings, title, year, handle)
    except RequestFailed:
        # Logged where it failed: Kodi is told the call failed, rather than found nothing,
        # and asks again on its next scan
        if listing:
            xbmcplugin.endOfDirectory(handle, succeeded=False)
        else:
            xbmcplugin.setResolvedUrl(handle, False, xbmcgui.ListItem(offscreen=True))
        return
    except HTTPError as exc:
        # A 404: what was asked for isn't there
        logger.info(f'{action}: not found ({exc})')
        if listing:
            xbmcplugin.endOfDirectory(handle)
        else:
            xbmcplugin.setResolvedUrl(handle, False, xbmcgui.ListItem(offscreen=True))
        return
    if not made:
        # Kodi waits on a call without a time limit until it is answered: one that can't be made,
        # as when what it needs is missing, fails
        logger.warning(f'{action or "A call"} not made, without what it needs: '
                       f'{sorted(params)} given')
        if listing:
            xbmcplugin.endOfDirectory(handle, succeeded=False)
        else:
            xbmcplugin.setResolvedUrl(handle, False, xbmcgui.ListItem(offscreen=True))
        return
    if listing:
        xbmcplugin.endOfDirectory(handle)


def _seasons_wanted(params):
    """The seasons Kodi 23 names for an episode list (seasons=1,2), or None for all"""
    try:
        return {int(n) for n in params.get('seasons', '').split(',') if n.strip()} or None
    except ValueError:
        logger.warning(f'seasons not read: {params.get("seasons")}')
        return None


def _unique_ids(params):
    """The unique ids Kodi passes with their types, {type: id}, or None: to getdetails when
    it refreshes a show (Kodi 22 and later), to getartwork (Kodi 23)"""
    try:
        unique_ids = json.loads(params.get('uniqueIDs') or 'null')
    except ValueError:
        logger.warning(f'uniqueIDs not read: {params.get("uniqueIDs")}')
        return None
    return unique_ids if isinstance(unique_ids, dict) and unique_ids else None


def _run_action(params, action, settings, title, year, handle):
    """Makes the call Kodi asked for: False when it can't, its action unknown or what it needs
    missing"""
    if 'action' not in params:
        return False
    if action == 'find' and title is not None:
        logger.debug("about to call search series")
        search_series(title, settings, handle, year)
    elif action == 'getdetails' and (params.get('url') or _unique_ids(params)):
        logger.debug("about to call get series details")
        get_series_details(
            urllib.parse.unquote_plus(params.get("url", "")), settings, handle,
            _unique_ids(params))
    elif action == 'getepisodelist' and params.get('url'):
        logger.debug("about to call get series episodes")
        get_series_episodes(
            urllib.parse.unquote_plus(params["url"]), settings, handle,
            _seasons_wanted(params), params.get('complete') == '1')
    elif action == 'getepisodedetails' and params.get('url'):
        logger.debug("about to call get episode details")
        get_episode_details(
            urllib.parse.unquote_plus(params["url"]), settings, handle)
    elif action == 'getartwork' and (params.get('id') or _unique_ids(params)):
        logger.debug("about to call get artworks")
        get_artworks(urllib.parse.unquote_plus(
            params.get("id", "")), settings, handle, _unique_ids(params))
    elif params['action'].lower() == 'nfourl' and params.get('nfo'):
        logger.debug('performing nfourl action')
        get_show_id_from_nfo(params['nfo'], settings, handle)
    else:
        return False
    return True
