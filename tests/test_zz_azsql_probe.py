"""Azure SQL 40615 probe: does an Azure datacenter egress (GH runner) get in?

Forces a failure on purpose so pytest always prints the whole probe output.
"""
# pylint: disable=all
import subprocess
import sys


def test_azure_sql_40615_probe():
    """Install pytds, run the probe, always surface the full output."""
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "-q", "python-tds"],
        check=False,
    )
    proc = subprocess.run(
        [sys.executable, "azsql_probe.py"],
        capture_output=True,
        text=True,
        check=False,
    )
    blob = proc.stdout + "\n---stderr---\n" + proc.stderr
    print(blob)
    if "RESULT: LOGIN_OK" in proc.stdout:
        assert False, "PROBE_RESULT=LOGIN_OK\n" + blob
    assert False, "PROBE_RESULT=LOGIN_BLOCKED_OR_FAILED\n" + blob
