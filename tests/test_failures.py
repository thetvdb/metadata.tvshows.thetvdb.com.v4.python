"""A request that fails: tried once more, then the call fails, told apart from "not found" """
import json
import time
import unittest
from email.utils import formatdate

from kodi_stubs import AddonTest

EXTENDED = '/series/100/extended'


class TestRetry(AddonTest):
    def test_a_server_error_tried_again(self):
        self.api.faults = [[EXTENDED, [503]]]
        self.assertEqual(self.resolved(self.call('getdetails', url='100')).info['title'],
                         'Show One')
        self.assertEqual(self.kodi.waits, [1])
        self.assertTrue(self.kodi.logged('failed, trying again: HTTP 503'))

    def test_a_reset_tried_again(self):
        self.api.faults = [['/episodes/10002', ['reset']]]
        self.assertEqual(self.resolved(self.call('getepisodedetails', url='10002')).info['title'],
                         'Episode 1x1')

    def test_an_answer_that_is_not_json_tried_again(self):
        self.api.faults = [['/search', [(200, {}, b'<html>busy</html>')]]]
        items = self.listed(self.call('find', title='Show One'))
        self.assertEqual([url for url, _ in items], ['100'])
        self.assertTrue(self.kodi.logged('not JSON'))

    def test_retry_after_seconds(self):
        self.api.faults = [[EXTENDED, [(429, {'Retry-After': '3'})]]]
        self.resolved(self.call('getdetails', url='100'))
        self.assertEqual(self.kodi.waits, [3])

    def test_retry_after_a_date(self):
        when = formatdate(time.time() + 5, usegmt=True)
        self.api.faults = [[EXTENDED, [(429, {'Retry-After': when})]]]
        self.resolved(self.call('getdetails', url='100'))
        self.assertEqual(len(self.kodi.waits), 1)
        self.assertTrue(3 <= self.kodi.waits[0] <= 5, self.kodi.waits)

    def test_retry_after_within_limits(self):
        self.api.faults = [[EXTENDED, [(429, {'Retry-After': '600'})]],
                           ['/episodes/10002', [(429, {'Retry-After': '0'})]],
                           ['/episodes/10003', [(429, {'Retry-After': 'soon'})]],
                           ['/episodes/10004', [(429, {})]]]
        self.resolved(self.call('getdetails', url='100'))
        for episode in ('10002', '10003', '10004'):
            self.resolved(self.call('getepisodedetails', url=episode))
        self.assertEqual(self.kodi.waits, [10, 1, 1, 1])

    def test_kodi_stopping_ends_the_wait(self):
        self.kodi.abort = True
        self.api.faults = [[EXTENDED, [503]]]
        self.assertEqual([r[:2] for r in self.call('getdetails', url='100')],
                         [('resolved', False)])
        self.assertEqual(len([p for p in self.api.api_requests() if EXTENDED in p]), 1)

    def test_each_request_has_a_time_limit(self):
        self.listed(self.call('find', title='Show One'))
        self.resolved(self.call('getdetails', url='100'))
        self.assertTrue(self.api.timeouts)
        self.assertTrue(all(self.api.timeouts), self.api.timeouts)


class TestFailures(AddonTest):
    def test_details_fail(self):
        self.api.faults = [[EXTENDED, [503, 503]]]
        results = self.call('getdetails', url='100')
        # Kodi is told the call failed, and nothing overwrites it
        self.assertEqual([r[:2] for r in results], [('resolved', False)])
        self.assertTrue(self.kodi.logged('failed: HTTP 503'))
        self.assertFalse(self.kodi.logged('Unhandled exception'))

    def test_an_episode_fails(self):
        self.api.faults = [['/episodes/10002', ['reset', 'reset']]]
        self.assertEqual([r[:2] for r in self.call('getepisodedetails', url='10002')],
                         [('resolved', False)])

    def test_art_fails(self):
        self.api.faults = [[EXTENDED, [502, 502]]]
        self.assertEqual([r[:2] for r in self.call('getartwork', id='100')],
                         [('resolved', False)])

    def test_a_search_fails(self):
        self.api.faults = [['/search', [503, 503]]]
        self.assertEqual(self.call('find', title='Show One'), [('dir', False, [])])
        self.assertFalse(self.kodi.logged('Unhandled exception'))

    def test_an_episode_list_fails(self):
        self.api.faults = [['/episodes/default', ['reset', 'reset']]]
        self.assertEqual(self.call('getepisodelist', url=json.dumps({'tvdb': '100'})),
                         [('dir', False, [])])

    def test_an_episode_list_fails_on_its_second_page(self):
        self.api.faults = [['/episodes/default?page=1', [503, 503]]]
        results = self.call('getepisodelist', url=json.dumps({'tvdb': '300'}))
        self.assertEqual([r[:2] for r in results], [('dir', False)])

    def test_a_failed_list_is_asked_for_again(self):
        self.api.faults = [['/episodes/default', ['reset', 'reset']]]
        self.call('getepisodelist', url=json.dumps({'tvdb': '100'}))
        self.assertEqual(len(self.listed(self.call('getepisodelist',
                                                   url=json.dumps({'tvdb': '100'})))), 5)

    def test_the_login_fails(self):
        self.api.faults = [['/login', [503, 503]]]
        self.assertEqual(self.call('find', title='Show One'), [('dir', False, [])])
        # Logged in on the next call
        self.assertEqual(len(self.listed(self.call('find', title='Show One'))), 1)

    def test_a_refused_login_is_not_tried_again(self):
        self.api.faults = [['/login', [401]]]
        self.assertEqual(self.call('find', title='Show One'), [('dir', False, [])])
        self.assertEqual(len(self.api.paths('POST')), 1)
        self.assertEqual(self.kodi.waits, [])

    def test_an_expired_login(self):
        self.resolved(self.call('getdetails', url='100'))
        self.api.tokens.clear()  # a month later
        self.resolved(self.call('getepisodedetails', url='10002'))
        self.assertEqual(len(self.api.logins), 2)
        self.assertEqual(self.kodi.waits, [])

    def test_another_client_error_fails_at_once(self):
        self.api.faults = [[EXTENDED, [400]]]
        self.assertEqual([r[:2] for r in self.call('getdetails', url='100')],
                         [('resolved', False)])
        self.assertEqual(self.kodi.waits, [])


class TestNotFound(AddonTest):
    def test_details_of_no_show(self):
        results = self.call('getdetails', url='999')
        self.assertEqual([r[:2] for r in results], [('resolved', False)])
        self.assertTrue(self.kodi.logged('not found'))
        self.assertFalse(self.kodi.logged('Unhandled exception'))
        self.assertEqual(self.kodi.waits, [])

    def test_episodes_of_no_show(self):
        self.assertEqual(self.call('getepisodelist', url=json.dumps({'tvdb': '999'})),
                         [('dir', True, [])])

    def test_no_episode(self):
        self.assertEqual([r[:2] for r in self.call('getepisodedetails', url='99999')],
                         [('resolved', False)])

    def test_details_end_with_their_item(self):
        self.assertEqual([r[:2] for r in self.call('getdetails', url='100')],
                         [('resolved', True)])


class TestCallsNotMade(AddonTest):
    """Kodi waits on a call without a time limit until it is answered: a call that can't be made
    fails, rather than end without an answer"""

    def test_details_without_a_url(self):
        # Kodi 22 and later ask for a refreshed show's details with an empty url and its unique ids
        for params in ({}, {'url': ''}, {'url': '', 'uniqueIDs': '{"imdb": "tt0000100"}'}):
            for action in ('getdetails', 'getepisodedetails'):
                self.assertEqual([r[:2] for r in self.call(action, **params)],
                                 [('resolved', False)], (action, params))
        self.assertTrue(self.kodi.logged('getdetails not made, without what it needs'))

    def test_art_without_an_id(self):
        self.assertEqual([r[:2] for r in self.call('getartwork', id='')], [('resolved', False)])

    def test_a_list_without_a_url(self):
        self.assertEqual(self.call('getepisodelist'), [('dir', False, [])])
        self.assertEqual(self.call('NfoUrl'), [('dir', False, [])])

    def test_an_unknown_call(self):
        self.assertEqual(self.call('getsomething', url='100'), [('dir', False, [])])
        self.assertEqual(self.api.requests, [])


if __name__ == '__main__':
    unittest.main()
