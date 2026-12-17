# Copyright (c) 2021, Roman Miroshnychenko
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
"""
A simple library for making HTTP requests with API similar to the popular "requests" library

It depends only on the Python standard library.

Supported:
* HTTP methods: GET, POST
* HTTP and HTTPS.
* Disabling SSL certificates validation.
* Request payload as form data and JSON.
* Custom headers.
* Basic authentication.
* Gzipped response content.
* A connection kept open to each site, for the requests after (see Session).

Not supported:
* Cookies.
* File upload.
"""
import gzip
import http.client
import io
import json as _json
import select
import ssl
import threading
from base64 import b64encode
from email.message import Message
from typing import Optional, Dict, Any, Tuple, Union, List
from urllib import request as url_request
from urllib.error import HTTPError as _HTTPError
from urllib.parse import urlparse, urlencode, urlsplit

__all__ = [
    'RequestException',
    'ConnectionError',
    'HTTPError',
    'get',
    'post',
]


class RequestException(IOError):

    def __repr__(self) -> str:
        return self.__str__()


class ConnectionError(RequestException):

    def __init__(self, message: str, url: str):
        super().__init__(message)
        self.message = message
        self.url = url

    def __str__(self) -> str:
        return f'ConnectionError for url {self.url}: {self.message}'


class HTTPError(RequestException):

    def __init__(self, response: 'Response'):
        self.response = response

    def __str__(self) -> str:
        return f'HTTPError: {self.response.status_code} for url: {self.response.url}'


class HTTPMessage(Message):

    def update(self, dct: Dict[str, str]) -> None:
        for key, value in dct.items():
            self[key] = value


class Response:
    NULL = object()

    def __init__(self):
        self.encoding: str = 'utf-8'
        self.status_code: int = -1
        self.headers: Dict[str, str] = {}
        self.url: str = ''
        self.content: bytes = b''
        self._text = None
        self._json = self.NULL

    def __str__(self) -> str:
        return f'<Response [{self.status_code}]>'

    def __repr__(self) -> str:
        return self.__str__()

    @property
    def ok(self) -> bool:
        return self.status_code < 400

    @property
    def text(self) -> str:
        """
        :return: Response payload as decoded text
        """
        if self._text is None:
            self._text = self.content.decode(self.encoding)
        return self._text

    def json(self) -> Optional[Union[Dict[str, Any], List[Any]]]:
        try:
            if self._json is self.NULL:
                self._json = _json.loads(self.content)
            return self._json
        except ValueError as exc:
            raise ValueError('Response content is not a valid JSON') from exc

    def raise_for_status(self) -> None:
        if not self.ok:
            raise HTTPError(self)


def _create_request(url_structure, params=None, data=None, headers=None, auth=None, json=None):
    query = url_structure.query
    if params is not None:
        separator = '&' if query else ''
        query += separator + urlencode(params)
    full_url = url_structure.scheme + '://' + url_structure.netloc + url_structure.path
    if query:
        full_url += '?' + query
    prepared_headers = HTTPMessage()
    if headers is not None:
        prepared_headers.update(headers)
    body = None
    if json is not None:
        body = _json.dumps(json).encode('utf-8')
        prepared_headers['Content-Type'] = 'application/json'
    if body is None and data is not None:
        body = urlencode(data).encode('utf-8')
        prepared_headers['Content-Type'] = 'application/x-www-form-urlencoded'
    if auth is not None:
        encoded_credentials = b64encode((auth[0] + ':' + auth[1]).encode('utf-8')).decode('utf-8')
        prepared_headers['Authorization'] = f'Basic {encoded_credentials}'
    if 'Accept-Encoding' not in prepared_headers:
        prepared_headers['Accept-Encoding'] = 'gzip'
    return url_request.Request(full_url, body, prepared_headers)


def post(url: str,
         params: Optional[Dict[str, Any]] = None,
         data: Optional[Dict[str, Any]] = None,
         headers: Optional[Dict[str, str]] = None,
         auth: Optional[Tuple[str, str]] = None,
         timeout: Optional[float] = None,
         verify: bool = True,
         json: Optional[Dict[str, Any]] = None) -> Response:
    """
    POST request

    This function assumes that a request body should be encoded with UTF-8
    and by default sends Accept-Encoding: gzip header to receive response content compressed.

    :param url: URL
    :param params: URL query params
    :param data: request payload as form data. If "data" or "json" are passed
        then a POST request is sent
    :param headers: additional headers
    :param auth: a tuple of (login, password) for Basic authentication
    :param timeout: request timeout in seconds
    :param verify: verify SSL certificates
    :param json: request payload as JSON. This parameter has precedence over "data", that is,
        if it's present then "data" is ignored.
    :return: Response object
    """
    url_structure = urlparse(url)
    request = _create_request(url_structure, params, data, headers, auth, json)
    try:
        status, response_headers, final_url, content = SESSION.send(request, timeout, verify)
        if response_headers.get('Content-Encoding') == 'gzip' and content:
            content = gzip.decompress(content)
    except Exception as exc:
        # No answer, or one cut short: a failure that may pass
        raise ConnectionError(str(exc) or type(exc).__name__, request.full_url) from exc
    response = Response()
    response.status_code = status
    response.headers = response_headers
    response.url = final_url
    response.content = content
    return response


# How a kept connection the server has closed meanwhile shows when it is used
_CLOSED = (http.client.RemoteDisconnected, http.client.BadStatusLine,
           http.client.CannotSendRequest, ConnectionResetError, ConnectionAbortedError,
           BrokenPipeError, ssl.SSLEOFError, ssl.SSLZeroReturnError)
# The largest error body read; a larger one, or one of unknown length, closes the connection
_MAX_ERROR_BODY = 65536
# The time limit to connect, in seconds, shorter than a request's: a site can give addresses
# that don't answer, each tried in turn for as long as this
CONNECT_TIMEOUT = 5
# The most connections kept open to a site, for requests sent together from several threads
MAX_KEPT = 4


class Session:
    """The connections kept open to each site, rather than a new connection, and its TLS
    handshake, for each request. Kodi runs the add-on's calls in an interpreter it keeps for them
    (reuselanguageinvoker), so the one instance, SESSION, serves them all. Requests sent together
    from several threads each have a connection of their own, up to MAX_KEPT of them kept."""

    def __init__(self):
        self._connections = {}  # (scheme, host, port, verify) -> idle connections, newest last
        self._lock = threading.Lock()
        self._contexts = {}  # verify -> SSL context
        self._proxies = None

    def send(self, request, timeout, verify=True):
        """Sends a urllib request on the connection kept open to its site: its status, headers,
        final URL and body. An error status is an answer, not an exception; a failure to get one
        raises."""
        parts = urlsplit(request.full_url)
        scheme, host = parts.scheme.lower(), parts.hostname
        if scheme not in ('http', 'https') or not host or self._proxied(scheme, host):
            return _send_urlopen(request, timeout, self._context(verify))
        key = (scheme, host, parts.port, verify)
        target = (parts.path or '/') + ('?' + parts.query if parts.query else '')
        headers = dict(request.header_items())
        for fresh in (False, True):
            conn = None if fresh else self._kept_connection(key, timeout)
            reused = conn is not None
            if conn is None:
                conn = self._new_connection(scheme, host, parts.port, timeout, verify)
            try:
                conn.request(request.get_method(), target, body=request.data, headers=headers)
                response = conn.getresponse()
            except _CLOSED:
                conn.close()
                if reused:
                    # The server closed it while it was kept: sent again on a new connection,
                    # which isn't the caller's retry
                    continue
                raise
            except BaseException:
                conn.close()
                raise
            if 300 <= response.status < 400 and response.status != 304:
                # A redirect, which urlopen() follows
                response.close()
                conn.close()
                return _send_urlopen(request, timeout, self._context(verify))
            if response.status >= 400 and not (
                    response.length is not None and response.length <= _MAX_ERROR_BODY):
                # The status comes with the headers, whatever the body does after them
                response.close()
                conn.close()
                return response.status, response.headers, request.full_url, b''
            try:
                content = response.read()
            except BaseException:
                conn.close()
                if response.status >= 400:
                    return response.status, response.headers, request.full_url, b''
                raise
            if response.will_close:
                conn.close()
            else:
                self._keep(key, conn)
            return response.status, response.headers, request.full_url, content

    def close(self):
        """Closes every connection kept open"""
        with self._lock:
            kept_now = [conn for idle in self._connections.values() for conn in idle]
            self._connections.clear()
        for conn in kept_now:
            conn.close()

    def _kept_connection(self, key, timeout):
        """A connection kept open to a site, the last used, unless the server has closed them"""
        while True:
            with self._lock:
                idle = self._connections.get(key)
                conn = idle.pop() if idle else None
            if conn is None:
                return None
            # Readable while no answer is awaited: the server has closed it
            try:
                closed = conn.sock is None or bool(select.select([conn.sock], [], [], 0)[0])
            except (OSError, ValueError):
                closed = True
            if not closed:
                conn.timeout = timeout
                conn.sock.settimeout(timeout)
                return conn
            conn.close()

    def _keep(self, key, conn):
        with self._lock:
            idle = self._connections.setdefault(key, [])
            idle.append(conn)
            other = idle.pop(0) if len(idle) > MAX_KEPT else None
        if other is not None:
            other.close()

    def _context(self, verify):
        if verify not in self._contexts:
            context = ssl.create_default_context()
            if not verify:
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
            self._contexts[verify] = context
        return self._contexts[verify]

    def _new_connection(self, scheme, host, port, timeout, verify):
        connect_timeout = min(timeout, CONNECT_TIMEOUT) if timeout else CONNECT_TIMEOUT
        if scheme == 'https':
            conn = http.client.HTTPSConnection(host, port, timeout=connect_timeout,
                                               context=self._context(verify))
        else:
            conn = http.client.HTTPConnection(host, port, timeout=connect_timeout)
        try:
            conn.connect()
            conn.timeout = timeout
            conn.sock.settimeout(timeout)
        except BaseException:
            conn.close()
            raise
        return conn

    def _proxied(self, scheme, host):
        """True when the system has a proxy for the site, which urlopen() goes through"""
        if self._proxies is None:
            self._proxies = url_request.getproxies()
        return scheme in self._proxies and not url_request.proxy_bypass(host)


def _send_urlopen(request, timeout, context):
    """A request through urlopen(), which follows redirects and goes through a proxy"""
    try:
        with url_request.urlopen(request, timeout=timeout, context=context) as fp:
            return fp.status, fp.headers, fp.url, fp.read()
    except _HTTPError as exc:
        try:
            content = exc.read() if exc.fp is not None else b''
        finally:
            exc.close()
        return exc.code, exc.headers or Message(), request.full_url, content


# The one session, for all the add-on's calls in an interpreter
SESSION = Session()


def get(url: str,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        auth: Optional[Tuple[str, str]] = None,
        timeout: Optional[float] = None,
        verify: bool = True) -> Response:
    """
    GET request

    This function by default sends Accept-Encoding: gzip header
    to receive response content compressed.

    :param url: URL
    :param params: URL query params
    :param headers: additional headers
    :param auth: a tuple of (login, password) for Basic authentication
    :param timeout: request timeout in seconds
    :param verify: verify SSL certificates
    :return: Response object
    """
    return post(url=url, params=params, headers=headers, auth=auth, timeout=timeout, verify=verify)
