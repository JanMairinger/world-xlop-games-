"""The CI fixture launcher must handle slow startup and fail clearly."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import unittest

from dream_mock_provider import wait_ready


class MockReadiness(unittest.TestCase):
    def test_waits_until_delayed_fixture_serves_http(self):
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1",0))
            port=reserve.getsockname()[1]
        # Longer than the fixed 200ms sleep that made the API restart flaky.
        script=("import sys,time; time.sleep(.65); "
                "from dream_mock_provider import MockOllama,HTTPServer; "
                "HTTPServer(('127.0.0.1',int(sys.argv[1])),MockOllama).serve_forever()")
        with subprocess.Popen([sys.executable,"-c",script,str(port)],cwd=Path(__file__).parent) as process:
            try:
                wait_ready(port,process.pid,timeout=4)
            finally:
                process.terminate()
                process.wait(timeout=3)

    def test_dead_child_and_unready_listener_have_bounded_diagnostics(self):
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1",0))
            port=reserve.getsockname()[1]
            with subprocess.Popen([sys.executable,"-c","pass"]) as dead:
                dead.wait(timeout=3)
                with self.assertRaisesRegex(SystemExit,"exited before readiness"):
                    wait_ready(port,dead.pid,timeout=1)
            started=time.monotonic()
            with self.assertRaisesRegex(SystemExit,"not ready .* after 0.3s"):
                wait_ready(port,os.getpid(),timeout=.3)
            self.assertLess(time.monotonic()-started,2.)
