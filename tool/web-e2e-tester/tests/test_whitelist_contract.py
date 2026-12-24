"""Defensive scope contract tests, using synthetic browser events and local files only."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from dcore import browser, capture, downloads, ops, session
from dcore.url_util import resolve_prefixes, url_matches_prefix


class ScopeTests(unittest.TestCase):
    def test_explicit_browser_path_is_used_without_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / 'selected browser.exe'
            exe.touch()
            exe.chmod(0o700)
            self.assertEqual(browser.resolve_browser_executable(str(exe)), str(exe))
            with self.assertRaises(FileNotFoundError):
                browser.resolve_browser_executable(str(exe.with_name('missing.exe')))

    def test_disconnect_session_closes_secondary_browser_wrappers_before_owner(self):
        order=[]
        stop=Mock(side_effect=lambda: order.append("capture"))
        secondary=Mock(close=Mock(side_effect=lambda: order.append("secondary")))
        primary=Mock(close=Mock(side_effect=lambda: order.append("primary")))
        playwright=Mock(stop=Mock(side_effect=lambda: order.append("playwright")))
        playwright._web_e2e_extra_browsers=[secondary]
        browser.disconnect_session(playwright,primary,stop)
        self.assertEqual(order,["capture","secondary","primary","playwright"])

    def test_disconnect_session_continues_cleanup_when_secondary_close_fails(self):
        secondary=Mock(); secondary.close.side_effect=RuntimeError("fixture")
        primary=Mock(); playwright=Mock(); playwright._web_e2e_extra_browsers=[secondary]
        browser.disconnect_session(playwright,primary)
        primary.close.assert_called_once()
        playwright.stop.assert_called_once()

    def test_origin_and_path_are_separate_scope_boundaries(self):
        scope = 'https://example.test/app'
        for allowed in ('https://example.test/app', 'https://example.test:443/app/orders?q=1',
                        'https://example.test:8443/app/orders'):
            self.assertTrue(url_matches_prefix(allowed, scope))
        for denied in ('https://other.test/app', 'http://example.test/app',
                       'https://example.test/application'):
            self.assertFalse(url_matches_prefix(denied, scope))
        explicit = 'https://example.test:8443/app'
        self.assertTrue(url_matches_prefix('https://example.test:8443/app/x', explicit))
        self.assertFalse(url_matches_prefix('https://example.test:9443/app/x', explicit))
        self.assertEqual(resolve_prefixes(['example.test', 'https://example.test']),
                         ['http://example.test/', 'https://example.test/'])
        self.assertTrue(url_matches_prefix('https://example.test/app#/orders/1', 'https://example.test/app#/orders'))
        self.assertFalse(url_matches_prefix('https://example.test/app#/settings', 'https://example.test/app#/orders'))

    def test_explicit_default_ports_remain_exact_when_written(self):
        self.assertFalse(url_matches_prefix('https://example.test:8443/app', 'https://example.test:443/app'))
        self.assertTrue(url_matches_prefix('https://example.test:443/app', 'https://example.test:443/app'))
        self.assertFalse(url_matches_prefix('http://example.test:8080/app', 'http://example.test:80/app'))

    def test_protocol_change_is_not_included_by_any_port_scope(self):
        self.assertTrue(url_matches_prefix('http://example.test:8443/app', 'example.test/app'))
        self.assertFalse(url_matches_prefix('https://example.test:8443/app', 'example.test/app'))

    def test_omitted_port_is_unrestricted_for_same_scheme_and_host(self):
        self.assertTrue(url_matches_prefix('https://example.test/app', 'https://example.test/app'))
        self.assertTrue(url_matches_prefix('https://example.test:443/app', 'https://example.test/app'))
        self.assertTrue(url_matches_prefix('https://example.test:8443/app/x', 'https://example.test/app'))
        self.assertFalse(url_matches_prefix('http://example.test:8443/app', 'https://example.test/app'))
        self.assertFalse(url_matches_prefix('https://other.test:8443/app', 'https://example.test/app'))
        self.assertFalse(url_matches_prefix('https://example.test:8443/application', 'https://example.test/app'))

    def test_explicit_port_matches_only_that_port_including_default_port(self):
        self.assertTrue(url_matches_prefix('https://example.test:8443/app/x', 'https://example.test:8443/app'))
        self.assertFalse(url_matches_prefix('https://example.test:9443/app/x', 'https://example.test:8443/app'))
        self.assertTrue(url_matches_prefix('https://example.test/app', 'https://example.test:443/app'))
        self.assertFalse(url_matches_prefix('https://example.test:8443/app', 'https://example.test:443/app'))
        self.assertTrue(url_matches_prefix('http://example.test:8080/app/x', 'example.test/app'))
        self.assertFalse(url_matches_prefix('https://example.test:8080/app/x', 'example.test/app'))

    def test_invalid_scope_or_unapproved_initial_page_prevents_launch(self):
        with patch.object(browser, 'resolve_browser_executable') as executable:
            with self.assertRaises(PermissionError):
                browser.init_session('fixture', ['https://example.test'], 'chrome', 'https://outside.test')
            with self.assertRaises(ValueError):
                browser.init_session('fixture', ['about:blank'], 'chrome')
            executable.assert_not_called()

    def test_file_scope_checks_path_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertTrue(url_matches_prefix((root/'site'/'index.html').as_uri(), str(root/'site')))
            self.assertFalse(url_matches_prefix((root/'site2'/'index.html').as_uri(), str(root/'site')))

    def test_js_redirect_discards_result_and_skips_followup_dom_reads(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(session, 'SESSION_BASE_DIR', tmp):
            Path(session.get_session_meta_file('fixture')).write_text('{"prefixes":["https://example.test"]}', encoding='utf-8')
            page = Mock(url='https://example.test/', **{'is_closed.return_value': False})

            def redirected(_):
                page.url = 'https://outside.test/'
                return 'discard this result'

            page.evaluate.side_effect = redirected
            with patch.object(ops, 'inject_api_hook') as hook, patch.object(ops, 'resolve_nav') as nav:
                with self.assertRaises(PermissionError):
                    ops.run_js(page, 'fixture', 'main', 'fixtureCommand()')
                hook.assert_not_called()
                nav.assert_not_called()
            self.assertFalse(Path(session.get_steps_file('fixture')).exists())


class CaptureScopeTests(unittest.TestCase):
    def test_untrusted_events_never_read_payload_and_trusted_cross_origin_api_survives(self):
        class Events:
            def __init__(self):
                self.callbacks = {}
            def on(self, name, callback):
                self.callbacks[name] = callback
            def remove_listener(self, name, callback):
                self.callbacks.pop(name)
            def emit(self, name, item):
                self.callbacks[name](item)

        events = Events()
        stop, drain = capture.enable_context_capture(events, ['https://example.test'])

        def fixture(page_url, frame_url, target='https://api.test/items', resource='fetch'):
            page = SimpleNamespace(url=page_url)
            root = SimpleNamespace(url=page_url, page=page, parent_frame=None)
            page.main_frame = root
            frame = root if page_url == frame_url else SimpleNamespace(url=frame_url, page=page, parent_frame=root)
            request = Mock(resource_type=resource, frame=frame, url=target, method='GET', headers={}, post_data=None)
            response = Mock(request=request, url=target, status=200, headers={}, **{'text.return_value': 'fixture'})
            return request, response

        good = fixture('https://example.test/', 'https://example.test/')
        other_page = fixture('https://outside.test/', 'https://outside.test/')
        other_frame = fixture('https://example.test/', 'https://outside.test/')
        new_blank = fixture('about:blank', 'about:blank', 'https://example.test/orders', 'document')
        for req, _ in (good, other_page, other_frame, new_blank):
            events.emit('request', req)
        for _, response in (other_page, good, new_blank, other_frame):
            events.emit('response', response)
        rows = drain()
        self.assertEqual([r['url'] for r in rows], ['https://api.test/items', 'https://example.test/orders'])
        for _, response in (other_page, other_frame):
            response.text.assert_not_called()
            response.body.assert_not_called()
        stop()

    def test_download_archive_requires_source_and_destination_scope(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(session, 'SESSION_BASE_DIR', tmp):
            guid = '00000000-1111-2222-3333-444444444444'
            source = downloads.download_dir('fixture') / guid
            source.parent.mkdir(parents=True)
            source.write_bytes(b'fixture')
            Path(session.get_session_meta_file('fixture')).write_text(json.dumps({'prefixes':['https://example.test']}), encoding='utf-8')
            entry = dict(download_id=guid, source_url='https://example.test/', source_frame_url='https://example.test/',
                         filename='example.csv', status='completed', url='https://outside.test/example.csv')
            dest = Path(tmp) / 'report' / 'downloads'
            self.assertEqual(downloads.resolve_download('fixture', entry, dest), {'download_id': guid, 'status': 'out_of_scope'})
            self.assertFalse(dest.exists())
            entry['url'] = 'https://example.test/export.csv'
            self.assertEqual(downloads.resolve_download('fixture', entry, dest)['status'], 'completed')


if __name__ == '__main__':
    unittest.main()
