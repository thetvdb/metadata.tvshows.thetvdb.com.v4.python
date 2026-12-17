import re
import uuid

import xbmc
from xbmcaddon import Addon

ADDON = Addon()
ADDON_ID = ADDON.getAddonInfo('id')

# What the log, which users post for help, mustn't show: the API keys, a subscriber's PIN and
# the login's token, as a field of a dict or JSON, a header, or wherever a value known is
_SECRET_FIELD = re.compile(r"""(["']?(?:apikey|pin|token)["']?\s*[:=]\s*)(["'])(?:(?!\2).)+\2""",
                           re.I)
_BEARER = re.compile(r"""(Bearer\s+)[^\s'"]+""")


class logger:
    log_message_prefix = '[{} ({})]: '.format(
        ADDON_ID, ADDON.getAddonInfo('version'))
    _hidden = set()

    @staticmethod
    def hide(*values):
        """Values the log shows as ***, wherever they are"""
        logger._hidden.update(str(value) for value in values if value and len(str(value)) > 3)

    @staticmethod
    def redact(message):
        message = _BEARER.sub(r'\1***', message)
        message = _SECRET_FIELD.sub(
            lambda match: match.group(1) + match.group(2) + '***' + match.group(2), message)
        for value in logger._hidden:
            message = message.replace(value, '***')
        return message

    @staticmethod
    def log(message, level=xbmc.LOGDEBUG):
        message = logger.log_message_prefix + logger.redact(str(message))
        xbmc.log(message, level)

    @staticmethod
    def info(message):
        logger.log(message, xbmc.LOGINFO)

    @staticmethod
    def error(message):
        logger.log(message, xbmc.LOGERROR)

    @staticmethod
    def debug(*messages):
        for message in messages:
            logger.log(message, xbmc.LOGDEBUG)

    @staticmethod
    def warning(message):
        logger.log(message, xbmc.LOGWARNING)


def create_uuid():
    return str(uuid.uuid4())
