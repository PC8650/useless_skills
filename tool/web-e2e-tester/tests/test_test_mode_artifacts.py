import contextlib
import io
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from dcore import downloads, session
from dcore.audit import build_audit
import report


class TestAuditArtifacts(unittest.TestCase):
    def test_report_joins_goal_click_route_verify_download_and_evidence(self):
        guid = '00000000-1111-2222-3333-444444444444'
        url = 'https://app.test/app#/export'
        rows = [
            {'seq': 1, 'action': 'init', 'url': 'https://app.test/'},
            {'seq': 2, 'action': 'act:click', 'gid': 1, 'url_before': 'https://app.test/app#/orders?filter=3',
             'url_after': 'https://app.test/app#/export?item=9', 'navigation': 'new_tab',
             'target_element': {'dump_id': 0, 'label': 'Export <report>', 'test_id': 'export'},
             'shot_readiness': {'status': 'ready', 'mode': 'navigation', 'captured': True},
             'downloads': [{'download_id': guid, 'filename': '../unsafe.html', 'status': 'pending',
                            'source_url': url, 'source_frame_url': url, 'url': 'https://app.test/exports/latest.csv'}]},
            {'seq': 3, 'action': 'verify', 'gid': 1, 'verification': {'status': 'pass'}},
            {'seq': 4, 'action': 'verify', 'gid': 1, 'verification': {'status': 'fail'}, 'shot': 'shot_0004.png',
             'shot_readiness': {'status': 'timeout', 'mode': 'navigation', 'captured': True}},
            {'seq': 5, 'action': 'dump', 'gid': 99, 'url': 'https://app.test/?q=1'},
        ]
        goals = [{'id': 1, 'title': 'Export', 'status': 'fail'}, {'id': 2, 'title': 'Not tested', 'status': 'pending'}]
        with tempfile.TemporaryDirectory() as tmp, patch.object(session, 'SESSION_BASE_DIR', tmp), patch.object(report, 'SESSION_BASE_DIR', tmp):
            src = downloads.download_dir('fixture') / guid
            src.parent.mkdir(parents=True)
            src.write_bytes(b'opaque fixture bytes')
            Path(session.get_steps_file('fixture')).write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')
            Path(session.get_session_meta_file('fixture')).write_text('{"prefixes":["https://app.test"]}', encoding='utf-8')
            session.save_goals('fixture', goals)
            with contextlib.redirect_stdout(io.StringIO()):
                report.main(['--session', 'fixture', '--out', tmp])
            root = Path(tmp) / 'report'
            audit = json.loads((root / 'llm/test_audit.json').read_text(encoding='utf-8'))
            bugs = json.loads((root / 'llm/bug_report.json').read_text(encoding='utf-8'))
            page = (root / 'html/report.html').read_text(encoding='utf-8')
            embedded = json.loads(re.search(r'id="__REPORT_DATA__">(.*?)</script>', page, re.S)[1])
            self.assertEqual(embedded['routes'], audit['routes'])
            self.assertEqual(embedded['steps'], audit['steps'])
            self.assertIn('id="row-2"', page)
            self.assertIn('id="goal-1"', page)
            self.assertIn('Export &lt;report&gt;', page)
            self.assertIn('等待超时 · 仅供现场诊断', page)
            self.assertEqual(bugs['bugs'][0]['verification']['shot_readiness']['status'], 'timeout')
            self.assertEqual(audit['goals'][0]['verify_seqs'], [3, 4])
            self.assertEqual(audit['goals'][0]['latest_verify_seq'], 4)
            self.assertEqual(audit['summary']['pending'], 1)
            self.assertEqual(audit['setup_step_seqs'], [1])
            self.assertEqual(audit['unresolved_goal_step_seqs'], [5])
            self.assertEqual(audit['steps'][0]['page']['before_url'], None)
            self.assertEqual(audit['steps'][1]['page']['source_route'], 'https://app.test/app#/orders')
            self.assertEqual(bugs['bugs'][0]['reproduction']['step_seqs'], [2, 3, 4])
            self.assertEqual(audit['steps'][3]['evidence_paths']['shot'], 'res/shot_0004.png')
            saved = audit['steps'][1]['downloads'][0]
            self.assertEqual(saved['status'], 'completed')
            self.assertEqual((root / saved['file']).read_bytes(), b'opaque fixture bytes')
            self.assertEqual(Path(saved['file']).suffix, '.download')
            self.assertTrue((root / 'README.md').is_file())

    def test_legacy_single_url_does_not_establish_navigation(self):
        step = build_audit('fixture', [{'seq': 1, 'action': 'act:click', 'element': 'Old label', 'url': 'https://app.test/b'}], [])['steps'][0]
        self.assertEqual(step['page']['transition'], 'unknown')
        self.assertIsNone(step['page']['before_url'])
        self.assertEqual(step['target_element']['label'], 'Old label')


class TestSessionTail(unittest.TestCase):
    def test_large_utf8_tail_and_old_step_patch(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(session, 'SESSION_BASE_DIR', tmp):
            s = 'fixture'
            for i in range(3):
                self.assertEqual(session.append_step(s, 'main', 'dump', '数据' * 4000), i + 1)
            p = Path(session.get_steps_file(s))
            prefix = p.read_bytes().splitlines(keepends=True)[:2]
            with p.open('ab') as f:
                f.write(b'\r\n  \r\n')
            session.patch_step(s, 3, detail='short')
            self.assertEqual(p.read_bytes().splitlines(keepends=True)[:2], prefix)
            session.patch_step(s, 1, detail='old')
            self.assertEqual(session.append_step(s, 'main', 'dump', 'new'), 4)
            self.assertEqual([r['seq'] for r in map(json.loads, p.read_bytes().splitlines())], [1, 2, 3, 4])

    def test_patch_step_and_append_step_preserve_old_jsonl_line_endings_and_bytes(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(session, 'SESSION_BASE_DIR', tmp):
            p = Path(session.get_steps_file('fixture'))
            p.write_bytes(b'{"seq": 1, "detail": "keep"}\r\n{"seq": 2, "detail": "old"}\n')
            first = p.read_bytes().splitlines(keepends=True)[0]
            session.patch_step('fixture', 2, detail='new')
            self.assertEqual(p.read_bytes().splitlines(keepends=True)[0], first)
            self.assertEqual(session.append_step('fixture', 'main', 'note', 'tail'), 3)

    def test_closed_goal_does_not_reclaim_setup_steps(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(session, 'SESSION_BASE_DIR', tmp), contextlib.redirect_stdout(io.StringIO()):
            parent = session.add_goal('fixture', 'Parent', 'Expected')
            child = session.add_goal('fixture', 'Child', 'Expected', parent_gid=parent)
            session.verify_goal('fixture', child, False)
            self.assertEqual(session.get_current_goal('fixture')['id'], parent)
            session.verify_goal('fixture', parent, True)
            self.assertIsNone(session.get_current_goal('fixture'))


class TestDownloadEvidence(unittest.TestCase):
    def test_pending_complete_canceled_and_invalid_ids(self):
        guid = '00000000-1111-2222-3333-444444444444'
        with tempfile.TemporaryDirectory() as tmp, patch.object(session, 'SESSION_BASE_DIR', tmp):
            item = {'download_id': guid, 'status': 'pending', 'filename': 'x.txt',
                    'source_url': 'https://app.test/orders', 'source_frame_url': 'https://app.test/orders',
                    'url': 'https://app.test/exports/x.txt'}
            Path(session.get_session_meta_file('fixture')).write_text('{"prefixes":["https://app.test"]}', encoding='utf-8')
            source = downloads.download_dir('fixture') / guid
            source.parent.mkdir(parents=True)
            source.with_suffix('.crdownload').write_bytes(b'incomplete')
            self.assertEqual(downloads.resolve_download('fixture', item)['status'], 'pending')
            source.write_bytes(b'complete')
            self.assertEqual(downloads.resolve_download('fixture', item)['received_bytes'], 8)
            self.assertEqual(downloads.resolve_download('fixture', {**item, 'status': 'canceled'})['status'], 'canceled')
            self.assertEqual(downloads.resolve_download('fixture', {**item, 'download_id': '../escape'})['status'], 'invalid')


if __name__ == '__main__':
    unittest.main()
