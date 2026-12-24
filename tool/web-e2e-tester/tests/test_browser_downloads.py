"""Opt-in Chromium fixture: no remote site, external dependency or user profile."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from dcore import session
from dcore.browser import resolve_browser_executable
from dcore.downloads import DownloadCapture


@unittest.skipUnless(os.environ.get('WEB_E2E_BROWSER_PATH'), 'Set WEB_E2E_BROWSER_PATH to opt in to browser fixtures')
class TestBrowserDownloads(unittest.TestCase):
    def test_download_events_and_bytes_survive_cdp_disconnect(self):
        from playwright.sync_api import sync_playwright
        exe = resolve_browser_executable(os.environ['WEB_E2E_BROWSER_PATH'])
        with tempfile.TemporaryDirectory() as tmp, patch.object(session, 'SESSION_BASE_DIR', tmp):
            profile = Path(tmp) / 'profile_fixture'
            page_file = Path(tmp) / 'fixture.html'
            page_file.write_text('''<button onclick="const a=document.createElement('a');a.download='export.csv';
            a.href=window.URL.createObjectURL(new Blob(['id,name\\n1,example']));document.body.appendChild(a);a.click();a.remove()">Export</button>''', encoding='utf-8')
            Path(session.get_session_meta_file('fixture')).write_text(
                json.dumps({'prefixes': [page_file.as_uri()]}), encoding='utf-8')
            proc = subprocess.Popen([
                exe, '--headless', '--remote-debugging-port=0', '--remote-debugging-address=127.0.0.1',
                '--no-proxy-server', '--no-first-run', '--no-default-browser-check', '--disable-background-networking',
                f'--user-data-dir={profile}', 'about:blank',
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                port_file = profile / 'DevToolsActivePort'
                deadline = time.monotonic() + 10
                while not port_file.exists() and time.monotonic() < deadline and proc.poll() is None:
                    time.sleep(0.05)
                port = int(port_file.read_text().splitlines()[0])
                with sync_playwright() as p:
                    browser = p.chromium.connect_over_cdp(f'http://127.0.0.1:{port}')
                    page = browser.contexts[0].pages[0]
                    url = page_file.as_uri()
                    page.goto(url)
                    tracker = DownloadCapture(browser, page, 'fixture', [url])
                    try:
                        self.assertTrue(tracker.available)
                        raw = []
                        tracker.cdp.on('Browser.downloadWillBegin', lambda event: raw.append(('browser', event)))
                        tracker.page_cdp.on('Page.downloadWillBegin', lambda event: raw.append(('page', event)))
                        page.on('download', lambda event: raw.append(('playwright', event.suggested_filename)))
                        page.on('pageerror', lambda err: raw.append(('pageerror', str(err))))
                        page.get_by_role('button', name='Export').click()
                        rows = tracker.collect(wait_ms=1500)
                        self.assertEqual(len(rows), 1, (rows, raw, tracker.frames, page.url,
                                                        list((profile / 'e2e-downloads').iterdir())))
                        self.assertEqual(rows[0]['status'], 'completed')
                        self.assertEqual(rows[0]['filename'], 'export.csv')
                        self.assertEqual(rows[0]['url'], 'blob:<browser-generated>')
                    finally:
                        tracker.close()
                        browser.close()
                from dcore.downloads import resolve_download
                archived = resolve_download('fixture', rows[0], Path(tmp) / 'report' / 'downloads')
                self.assertEqual(archived['status'], 'completed')
                self.assertEqual((Path(tmp) / 'report' / archived['file']).read_bytes(), b'id,name\n1,example')
            finally:
                proc.terminate()
                proc.wait(timeout=15)


if __name__ == '__main__':
    unittest.main()
