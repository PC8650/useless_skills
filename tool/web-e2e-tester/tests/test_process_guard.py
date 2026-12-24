"""Process ownership and Windows process-output contract tests."""
import contextlib
import io
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import driver


class ProcessGuardTests(unittest.TestCase):
    def test_numeric_markers_use_digit_boundaries(self):
        self.assertTrue(driver._marker_matches("chrome --remote-debugging-port=9229", ["9229"]))
        self.assertFalse(driver._marker_matches("chrome --remote-debugging-port=19229", ["9229"]))
        self.assertTrue(driver._marker_matches("python fixture_session", ["fixture_session"]))

    def test_windows_process_listing_parses_pid_name_and_command(self):
        raw="1234\tchrome.exe\tchrome --remote-debugging-port=9229 --user-data-dir=fixture\n"
        with patch.object(driver.os,"name","nt"), patch.object(driver,"_ps_windows",return_value=raw):
            rows=driver._matching_processes(["9229"])
        self.assertEqual(rows,[{"pid":1234,"name":"chrome.exe","cmdline":"chrome --remote-debugging-port=9229 --user-data-dir=fixture"}])

    def test_windows_kill_uses_process_name_from_three_column_output(self):
        args=SimpleNamespace(session="fixture",pid=1234)
        raw="1234\tchrome.exe\tchrome --remote-debugging-port=9229 --user-data-dir=fixture"
        result=Mock(returncode=0)
        with patch.object(driver.os,"name","nt"), patch.object(driver,"_session_markers",return_value=(["fixture","9229","1234"],9229,1234)), patch.object(driver,"_ps_windows",return_value=raw), patch("subprocess.run",return_value=result) as run, contextlib.redirect_stdout(io.StringIO()) as output:
            driver.cmd_kill(args)
        self.assertIn("[chrome.exe]",output.getvalue())
        self.assertEqual(run.call_args.args[0], ["taskkill","/F","/PID","1234"])


if __name__ == "__main__":
    unittest.main()
