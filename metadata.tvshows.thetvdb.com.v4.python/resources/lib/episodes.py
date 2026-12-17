from collections import defaultdict

import xbmcgui
import xbmcplugin
import json

from . import tvdb
from .infotag import add_artwork, set_cast, set_details, set_unique_ids
from .nfo import parse_episode_guide_url
from .utils import logger
from .series import get_unique_ids, ARTWORK_URL_PREFIX


# add the episodes of a series to the list


# The most episodes whose details an episode list gives (complete=1). TheTVDB has no list with
# them, so each is a request; a longer list is left to getepisodedetails, for each file matched.
MAX_COMPLETE_EPISODES = 500


def get_series_episodes(show_ids, settings, handle, seasons=None, complete=False):
    logger.debug(f'Find episodes of tvshow with id {show_ids}')
    try:
        all_ids = json.loads(show_ids)
        show_id = all_ids.get('tvdb')
        if not show_id:
            show_id = str(show_ids)
    except (ValueError, AttributeError):
        show_id = str(show_ids)
        if show_id.isdigit():
            logger.error(
                'using deprecated episodeguide format, this show should be refreshed or rescraped')
    if not show_id:
        raise RuntimeError(
            'No tvdb show id found in episode guide, this show should be refreshed or rescraped')
    elif not str(show_id).isdigit():
        # Kodi has a bug: when a show directory contains an XML NFO file with
        # episodeguide URL, that URL is always passed here regardless of
        # the actual parsing result in get_show_id_from_nfo()
        parse_result = parse_episode_guide_url(show_id)
        if not parse_result:
            return

        if parse_result.provider == 'thetvdb':
            show_id = parse_result.show_id
            logger.debug(f'Changed show id to {show_id}')

    client = tvdb.Client(settings)
    episodes = client.get_series_episodes_api(show_id, settings)

    if not episodes:
        return  # an empty list: the show has none

    if seasons:
        # Kodi names the seasons of the files it has to match (seasons=1,2): only those are
        # listed, when the show has them
        wanted = [ep for ep in episodes if ep.get('seasonNumber') in seasons]
        if wanted:
            episodes = wanted
        else:
            logger.info(f'Show {show_id} has none of the seasons {sorted(seasons)}: all listed')

    # Kodi asks next for the details of the episodes it has files of, in this order: an episode
    # not kept is fetched together with the ones listed after it
    client.listed.put(show_id, [ep['id'] for ep in episodes])

    # Kodi 23's scanner (xbmc/xbmc#30426) takes an episode's details from its list item, when the
    # list gives them (complete=1), rather than call getepisodedetails for it
    full = {}
    if complete:
        if len(episodes) <= MAX_COMPLETE_EPISODES:
            full = client.get_episodes_details_api([ep['id'] for ep in episodes], settings)
        else:
            logger.info(f'{len(episodes)} episodes listed without their details, more than '
                        f'{MAX_COMPLETE_EPISODES}')

    for ep in episodes:
        if ep['id'] in full:
            # As getepisodedetails gives them. An item without them, unmarked, Kodi takes only
            # the list's fields of, and asks getepisodedetails for if it matches a file.
            liz = _episode_item(full[ep['id']], {'season': ep['seasonNumber'],
                                                 'episode': ep['number']})
            liz.setProperty('video.complete', 'true')
            xbmcplugin.addDirectoryItem(
                handle=handle,
                url=str(ep['id']),
                listitem=liz,
                isFolder=True
                )
            continue
        liz = xbmcgui.ListItem(ep['name'], offscreen=True)
        details = {
            'title': ep['name'],
            'season': ep['seasonNumber'],
            'episode': ep['number'],
        }
        date_string = ep.get("aired")
        if date_string:
            year = int(date_string.split("-")[0])
            details['premiered'] = details['date'] = date_string
            details['year'] = year
            details['aired'] = ep['aired']
        logger.debug("details in episodes.py")
        logger.debug(details)
        set_details(liz, details)
        xbmcplugin.addDirectoryItem(
            handle=handle, 
            url=str(ep['id']),
            listitem=liz, 
            isFolder=True
            )

# get the details of the found episode
def get_episode_details(id, settings, handle):
    logger.debug(f'Find info of episode with id {id}')
    client = tvdb.Client(settings)
    ep = client.get_episode_details_api(id, settings)
    if not ep:
        xbmcplugin.setResolvedUrl(
            handle, False, xbmcgui.ListItem(offscreen=True))
        return
    xbmcplugin.setResolvedUrl(
        handle=handle,
        succeeded=True,
        listitem=_episode_item(ep))


def _episode_item(ep, listed=None):
    """An episode's details on a list item, with the list's own fields given, if any"""
    liz = xbmcgui.ListItem(ep["name"], offscreen=True)
    cast = get_episode_cast(ep)
    rating = get_rating(ep)
    tags = get_tags(ep)
    duration_minutes = ep.get('runtime') or 0

    details = {
        'title': ep["name"],
        'plot': ep["overview"],
        'plotoutline': ep["overview"],
        'premiered': ep["aired"],
        'aired': ep["aired"],
        'mediatype': 'episode',
        'director': cast["directors"],
        'writer': cast["writers"],
        'mpaa': rating,
        'duration': duration_minutes * 60,
    }

    if ep.get("airsAfterSeason"):
        details['sortseason'] = ep.get("airsAfterSeason")    
        details['sortepisode'] = 4096
    if ep.get("airsBeforeSeason"):
        details['sortseason'] = ep.get("airsBeforeSeason")
        details['sortepisode'] = 0
    if ep.get("airsBeforeEpisode"):
        details['sortepisode'] = ep.get("airsBeforeEpisode")
    if tags:
        details["tag"] = tags
    if listed:
        details.update(listed)

    set_details(liz, details)

    unique_ids = get_unique_ids(ep)
    set_unique_ids(liz, unique_ids, 'tvdb')
    guest_stars = cast['guest_stars']
    if guest_stars:
        set_cast(liz, guest_stars)
    if ep.get("image"):
        add_artwork(liz, ep["image"], 'thumb')
    return liz


def get_episode_cast(ep):
    cast = defaultdict(list)
    characters = ep.get('characters')
    if characters:
        for char in characters:
            if char['peopleType'] == 'Writer':
                cast['writers'].append(char['personName'])
            elif char['peopleType'] == 'Director':
                cast['directors'].append(char['personName'])
            elif char['peopleType'] == 'Guest Star':
                person_info = {'name': char.get('personName') or ''}
                thumbnail = char.get('image') or char.get('personImgURL') or ''
                if thumbnail and not thumbnail.startswith(ARTWORK_URL_PREFIX):
                    thumbnail = ARTWORK_URL_PREFIX + thumbnail
                if thumbnail:
                    person_info['thumbnail'] = thumbnail
                cast['guest_stars'].append(person_info)
    return cast


def get_rating(ep):
    ratings = ep.get("contentRatings", [])
    rating = ''
    if len(ratings) == 1:
        rating = ratings[0]['country'] + ': ' + ratings[0]["name"]
    if not rating:
        for r in ratings:
            if r["country"] == "usa":
                rating = 'USA: ' + r["name"]
    return rating


def get_tags(ep):
    tags = []
    tag_options = ep.get("tagOptions", [])
    if tag_options:
        for tag in tag_options:
            tags.append(tag["name"])
    return tags
