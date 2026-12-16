import xbmcgui
import xbmcplugin

from .infotag import add_artwork, set_fanart
from .tvdb import Client, get_artworks_from_show, get_language
from .utils import logger
from collections import defaultdict

MAX_IMAGES_NUMBER = 10


def add_artworks(show, liz, language, max_season_images_number):
    
    artworks = get_artworks_from_show(show, language)
    fanarts = artworks.pop("fanarts")
    season_posters = artworks.pop("season_posters")

    for art_type, images in artworks.items():
        for image in images[:MAX_IMAGES_NUMBER]:
            add_artwork(liz, image['image'], art_type)

    season_posters_dict = defaultdict(list)
    for image, season_number in season_posters:
        season_posters_dict.setdefault(season_number, []).append(image)

    for season_number, images in season_posters_dict.items():
        for image in images[:max_season_images_number]:
            add_artwork(liz, image, 'poster', season=season_number)

    fanart_items = []
    for fanart in fanarts[:MAX_IMAGES_NUMBER]:
        fanart_items.append(
            {'image': fanart["image"], 'preview': fanart["thumbnail"]})
    set_fanart(liz, fanart_items)


# The sites whose ids can lead to TheTVDB's: Kodi's unique id type -> TheTVDB's source name
REMOTE_ID_SOURCES = (('imdb', 'IMDB'), ('tmdb', 'TheMovieDB.com'))


def find_show_id(tvdb_client, default_id, unique_ids):
    """The show's TVDB id. Kodi passes getartwork the show's default unique id, which an nfo or
    another scraper can make another site's. Kodi 23 passes it the unique ids too, with their
    types, and Kodi 22 and later pass them alone to getdetails when they refresh a show: TheTVDB's
    among them is taken, else one found from another site's, else none, rather than take another
    site's id for TheTVDB's."""
    if unique_ids:
        if unique_ids.get('tvdb'):
            return str(unique_ids['tvdb'])
        for kind, source_name in REMOTE_ID_SOURCES:
            if unique_ids.get(kind):
                show_id = tvdb_client.find_series_by_remote_id(unique_ids[kind], source_name)
                if show_id:
                    return show_id
        return None
    if str(default_id).startswith('tt'):
        # Without the unique ids (Kodi 22), an IMDb id still shows what it is
        return tvdb_client.find_series_by_remote_id(default_id, 'IMDB')
    return default_id


def get_artworks(id, settings, handle, unique_ids=None):
    tvdb_client = Client(settings)
    show_id = find_show_id(tvdb_client, id, unique_ids)
    if not show_id:
        logger.info(f'No TVDB id for the art of the show with the ids {unique_ids or id}')
        xbmcplugin.setResolvedUrl(
            handle, False, xbmcgui.ListItem(offscreen=True))
        return

    show = tvdb_client.get_series_details_api(show_id, settings)
    if not show:
        xbmcplugin.setResolvedUrl(
            handle, False, xbmcgui.ListItem(offscreen=True))
        return
    liz = xbmcgui.ListItem(id, offscreen=True)
    language = get_language(settings)
    max_season_images = int(settings.get("max_season_images"))
    add_artworks(show, liz, language, max_season_images)
    xbmcplugin.setResolvedUrl(handle=handle, succeeded=True, listitem=liz)
