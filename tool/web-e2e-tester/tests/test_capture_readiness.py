"""Regression coverage for bounded screenshot waits and new-tab recovery."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from dcore import interact, ops, session
from dcore.browser import resolve_browser_executable


class TestNewPageRecovery(unittest.TestCase):
    def test_closed_source_pumps_context_until_same_url_popup_is_ready(self):
        url = 'https://app.test/form'
        source = Mock(url=url, **{'is_closed.return_value': True})
        popup = Mock(url='about:blank', **{'is_closed.return_value': False})
        other = Mock(url='https://unrelated.test/', **{'is_closed.return_value': False})
        context = Mock(pages=[popup, other])

        def dispatch(*args, **kwargs):
            popup.url = url
            raise TimeoutError('no new page event: existing blank page navigated')

        context.wait_for_event.side_effect = dispatch
        pages, reconnected = ops._find_new_pages(context, source, {source}, {url}, ['https://app.test'], None, None, .35)
        self.assertEqual(pages, [popup])
        self.assertIsNone(reconnected)
        source.wait_for_timeout.assert_not_called()

    def test_cdp_retries_transient_inspection_and_reconnect(self):
        before, after = 'https://app.test/a', 'https://app.test/b'
        source = Mock(url=before, **{'is_closed.return_value': False})
        popup = Mock(url=after, **{'is_closed.return_value': False})
        context = SimpleNamespace(pages=[source])
        browser = SimpleNamespace(contexts=[SimpleNamespace(pages=[popup])])
        clock = [0.0]

        def advance(ms):
            clock[0] += ms / 1000

        source.wait_for_timeout.side_effect = advance
        pw = Mock()
        pw.chromium.connect_over_cdp.side_effect = [OSError('transient disconnect'), browser]
        payload = json.dumps([{'type': 'page', 'url': after}]).encode()
        with patch.object(ops.time, 'monotonic', side_effect=lambda: clock[0]), patch(
                'urllib.request.urlopen', side_effect=[OSError('transient /json'), io.BytesIO(payload), io.BytesIO(payload)]) as inspect:
            pages, reconnected = ops._find_new_pages(context, source, {source}, {before}, ['https://app.test'], pw, 9229, 1.2)
        self.assertEqual(inspect.call_count, 3)
        self.assertEqual(pw.chromium.connect_over_cdp.call_count, 2)
        self.assertIs(reconnected, browser)
        self.assertEqual(pages, [popup])


class TestShotFallback(unittest.TestCase):
    def test_cdp_capture_is_still_available_after_primary_failure(self):
        page = Mock()
        page.screenshot.side_effect = TimeoutError
        page.context.new_cdp_session.return_value.send.return_value = {'data': 'aW1hZ2U='}
        with tempfile.TemporaryDirectory() as tmp, patch.object(session, 'SESSION_BASE_DIR', tmp):
            name = interact.capture_shot(page, 'fixture', 1, prepared=True)
            self.assertEqual((Path(tmp) / 'shots_fixture' / name).read_bytes(), b'image')
        page.context.new_cdp_session.return_value.detach.assert_called_once()

    def test_scope_is_rechecked_after_wait(self):
        page = Mock(url='https://app.test/', **{'is_closed.return_value': False})
        def redirect(*args, **kwargs):
            page.url = 'https://outside.test/'
            return 'stable'

        with tempfile.TemporaryDirectory() as tmp, patch.object(session, 'SESSION_BASE_DIR', tmp):
            Path(session.get_session_meta_file('fixture')).write_text('{"prefixes":["https://app.test"]}', encoding='utf-8')
            state = {}
            with patch.object(interact, 'wait_stable', side_effect=redirect), patch.object(interact, 'wait_subframes_loaded') as frames:
                self.assertEqual(interact.capture_shot_dedup(page, 'fixture', 1, readiness=state), (None, False, None))
            frames.assert_not_called()
            self.assertEqual(state['status'], 'page_unavailable')
            page.screenshot.assert_not_called()


@unittest.skipUnless(os.environ.get('WEB_E2E_BROWSER_PATH'), 'Set WEB_E2E_BROWSER_PATH to opt in to browser fixtures')
class TestBrowserReadiness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        exe = resolve_browser_executable(os.environ['WEB_E2E_BROWSER_PATH'])
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        cls.browser = cls.pw.chromium.launch(headless=True, executable_path=exe,
                                             args=['--no-proxy-server', '--disable-background-networking'])
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        base = patch.object(session, 'SESSION_BASE_DIR', self.tmp.name)
        base.start()
        self.addCleanup(base.stop)
        self.prefix = self.root.as_uri()
        Path(session.get_session_meta_file('fixture')).write_text(json.dumps({'prefixes': [self.prefix]}), encoding='utf-8')
        self.ctx = self.browser.new_context()
        self.addCleanup(self.ctx.close)
        self.page = self.ctx.new_page()

    def open(self, name, html):
        file = self.root / name
        file.write_text(html, encoding='utf-8')
        self.page.goto(file.as_uri())

    def take(self, seq=1, **kwargs):
        state = {}
        shot, skipped, evidence = interact.capture_shot_dedup(self.page, 'fixture', seq, readiness=state, **kwargs)
        if shot:
            self.assertTrue((Path(session.get_shots_dir('fixture')) / shot).is_file())
        return shot, skipped, evidence, state

    def test_empty_app_waits_then_locates_late_business_target(self):
        self.open('spa.html', '<main id="app" aria-busy="true"></main>')
        self.page.evaluate('''() => { setTimeout(() => { const root = document.querySelector('main');
            root.innerHTML = '<p>Shell loaded</p>'; root.removeAttribute('aria-busy'); }, 500);
            setTimeout(() => { document.querySelector('main').insertAdjacentHTML('beforeend', '<p id="result">Ready row</p>'); }, 1700);
        }''')
        shot, skipped, evidence, state = self.take(evidence='css:#result')
        self.assertTrue(shot)
        self.assertFalse(skipped)
        self.assertTrue(evidence['inViewport'])
        self.assertEqual(state['status'], 'ready', state)
        self.assertEqual(state['mode'], 'navigation')

    def test_late_iframe_is_observed_during_navigation_wait(self):
        (self.root / 'child.html').write_text('<p id="child">Embedded application</p>', encoding='utf-8')
        self.open('outer.html', '<p>Shell</p>')
        self.page.evaluate('''() => { setTimeout(() => { const frame = document.createElement('iframe');
            frame.onload = () => { window.childLoaded = true; }; frame.src = 'child.html'; document.body.append(frame); }, 800); }''')
        shot, _, _, state = self.take()
        self.assertTrue(shot)
        self.assertEqual(state.get('frames'), 'stable', state)
        self.assertTrue(self.page.evaluate('window.childLoaded'))
        self.assertTrue(self.page.frame_locator('iframe').locator('#child').is_visible())

    def test_blank_timeout_is_diagnostic_and_does_not_seed_dedup(self):
        self.open('blank.html', '<main></main>')
        shot, skipped, _, state = self.take()
        self.assertTrue(shot)
        self.assertFalse(skipped)
        self.assertEqual(state['status'], 'timeout', state)
        self.assertNotIn('last_shot_fp', session.load_state('fixture'))
        self.page.evaluate("() => { document.querySelector('main').textContent = 'Loaded'; }")
        self.assertEqual(self.take(seq=2)[3]['status'], 'ready')
        self.assertEqual(self.take(seq=3)[3]['status'], 'skipped_unchanged')

    def test_source_can_close_after_opening_a_trusted_tab(self):
        (self.root / 'result.html').write_text('<main>Trusted result</main>', encoding='utf-8')
        (self.root / 'source.html').write_text('''<button data-agent-id="0" onclick="window.open('result.html'); window.close()">
            Open result</button>''', encoding='utf-8')
        self.open('launch.html', '<button onclick="window.open(\'source.html\')">Launch</button>')
        with self.page.expect_popup() as popup:
            self.page.get_by_role('button', name='Launch').click()
        source = popup.value
        source.wait_for_load_state('load')
        step_seq = ops.do_action(source, 'fixture', 'main', 'click', 0, shot=True, cdp_get=lambda: [])
        step = json.loads(Path(session.get_steps_file('fixture')).read_text(encoding='utf-8'))
        self.assertTrue(source.is_closed())
        self.assertEqual(step['seq'], step_seq)
        self.assertEqual(step['navigation'], 'new_tab')
        self.assertTrue(step['url_after'].endswith('/result.html'))
        self.assertEqual(step['shot_readiness']['status'], 'ready', step)
        self.assertTrue(step.get('shot'))


if __name__ == '__main__':
    unittest.main()
