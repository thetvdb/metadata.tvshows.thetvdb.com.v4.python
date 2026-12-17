"""A list item's video details, set through its InfoTagVideo where this Kodi has the setters.

ListItem.setInfo(), setCast(), setUniqueIDs() and addAvailableArtwork() are deprecated since Kodi
20, and setAvailableFanart() since Kodi 22: each call logs a warning, tens of thousands in a scan.
Kodi 19, which the add-on still supports, has no InfoTagVideo setters, and Kodi 20 and 21 no
InfoTagVideo.setAvailableFanart(): the ListItem's own are used there.

The values are given as setInfo() reads them, so that the library gets the same either way: a
missing number is 0, a missing text empty, and a text given for a list is split at " / ".
"""
import xbmc

# Kodi's default videoItemSeparator, at which setInfo() splits a text given for a list
_SEPARATOR = ' / '

# setInfo()'s keys the add-on uses, and the InfoTagVideo setter of each
_TEXTS = {
    'title': 'setTitle',
    'tvshowtitle': 'setTvShowTitle',
    'plot': 'setPlot',
    'plotoutline': 'setPlotOutline',
    'episodeguide': 'setEpisodeGuide',
    'mediatype': 'setMediaType',
    'premiered': 'setPremiered',
    'aired': 'setFirstAired',
    'status': 'setTvShowStatus',
    'mpaa': 'setMpaa',
}
_NUMBERS = {
    'year': 'setYear',
    'season': 'setSeason',
    'episode': 'setEpisode',
    'duration': 'setDuration',
    'sortseason': 'setSortSeason',
    'sortepisode': 'setSortEpisode',
}
_LISTS = {
    'studio': 'setStudios',
    'genre': 'setGenres',
    'country': 'setCountries',
    'director': 'setDirectors',
    'writer': 'setWriters',
    'tag': 'setTags',
}


def _video_tag(liz, setter='setTitle'):
    """The item's InfoTagVideo, when this Kodi has the setter, else None"""
    get_tag = getattr(liz, 'getVideoInfoTag', None)
    tag = get_tag() if get_tag else None
    return tag if hasattr(tag, setter) else None


def set_details(liz, details):
    """What setInfo('video', details) sets, details being keyed as setInfo()'s are"""
    tag = _video_tag(liz)
    if tag is None:
        liz.setInfo('video', details)
        return
    for key, value in details.items():
        if key == 'date':
            liz.setDateTime(value or '')  # the item's date, not deprecated
        elif key in _TEXTS:
            getattr(tag, _TEXTS[key])('' if value is None else str(value))
        elif key in _NUMBERS:
            getattr(tag, _NUMBERS[key])(int(value) if value not in (None, '') else 0)
        elif key in _LISTS:
            if isinstance(value, (list, tuple)):
                values = ['' if item is None else str(item) for item in value]
            else:
                values = str(value).split(_SEPARATOR) if value else []
            getattr(tag, _LISTS[key])(values)
        else:
            raise KeyError(f'No InfoTagVideo setter for "{key}"')


def set_cast(liz, cast):
    """What setCast(cast) sets: dicts of name, and role, thumbnail and order if any"""
    tag = _video_tag(liz, 'setCast')
    if tag is None:
        liz.setCast(cast)
        return
    tag.setCast([xbmc.Actor(person.get('name') or '', person.get('role') or '',
                            int(person.get('order', -1)), person.get('thumbnail') or '')
                 for person in cast])


def set_unique_ids(liz, unique_ids, default):
    """What setUniqueIDs(unique_ids, default) sets"""
    tag = _video_tag(liz, 'setUniqueIDs')
    if tag is None:
        liz.setUniqueIDs(unique_ids, default)
        return
    tag.setUniqueIDs({kind: str(value) for kind, value in unique_ids.items()}, default)


def add_artwork(liz, url, art_type, season=-1):
    """What addAvailableArtwork(url, art_type, season=season) adds"""
    tag = _video_tag(liz, 'addAvailableArtwork')
    if tag is None:
        liz.addAvailableArtwork(url, art_type, season=season)
    else:
        tag.addAvailableArtwork(url, art_type, season=season)


def set_fanart(liz, images):
    """What setAvailableFanart(images) sets: dicts of image and preview"""
    tag = _video_tag(liz, 'setAvailableFanart')
    if tag is None:
        liz.setAvailableFanart(images)
    else:
        tag.setAvailableFanart(images)
