import os
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class WebSmokeRetryTests(unittest.TestCase):
    def test_start_stack_retries_bind_collision_and_cleans_partial_stack(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            fake_bin = temp / "bin"
            fake_bin.mkdir()
            fake_docker = fake_bin / "docker"
            fake_docker.write_text(
                """#!/usr/bin/env bash
set -euo pipefail
state=${FAKE_STATE:?}
printf 'args=%s api=%s web=%s\\n' "$*" "${API_HOST_PORT:-}" "${WEB_HOST_PORT:-}" >> "${FAKE_LOG:?}"
if [[ " $* " == *" up "* ]]; then
  count=$(cat "$state" 2>/dev/null || printf '0')
  if [[ "$count" == 0 ]]; then
    printf '1\n' > "$state"
    : > "${FAKE_PARTIAL:?}"
    printf '%s\n' 'ports are not available: address already in use' >&2
    exit 1
  fi
  : > "${FAKE_SUCCESS:?}"
  exit 0
fi
if [[ " $* " == *" down "* ]]; then
  rm -f "${FAKE_PARTIAL:?}"
  : > "${FAKE_CLEANUP:?}"
  exit 0
fi
exit 0
"""
            )
            fake_docker.chmod(0o755)
            state = temp / "state"
            port_state = temp / "port-state"
            partial = temp / "partial-resource"
            success = temp / "success"
            cleanup = temp / "cleanup"
            log = temp / "docker.log"
            harness = """
source staging/web_smoke.sh
compose=(docker compose -p test -f docker-compose.yml)
next_port() {
  value=$(cat "$FAKE_PORT_STATE" 2>/dev/null || printf '61000')
  value=$((value + 1))
  printf '%s\\n' "$value" > "$FAKE_PORT_STATE"
  printf '%s\\n' "$value"
}
start_stack
test -f "$FAKE_SUCCESS"
test -f "$FAKE_CLEANUP"
"""
            environment = os.environ.copy()
            environment["PATH"] = f"{fake_bin}:{environment['PATH']}"
            environment["FAKE_STATE"] = str(state)
            environment["FAKE_PORT_STATE"] = str(port_state)
            environment["FAKE_PARTIAL"] = str(partial)
            environment["FAKE_SUCCESS"] = str(success)
            environment["FAKE_CLEANUP"] = str(cleanup)
            environment["FAKE_LOG"] = str(log)

            result = subprocess.run(
                ["bash", "-c", harness],
                cwd=ROOT,
                env=environment,
                check=False,
                text=True,
                capture_output=True,
            )

            details = result.stdout + result.stderr
            if log.exists():
                details += log.read_text()
            self.assertEqual(result.returncode, 0, details)
            self.assertEqual(state.read_text(), "1\n")
            self.assertTrue(success.exists())
            self.assertTrue(cleanup.exists())
            self.assertFalse(partial.exists())
            up_attempts = [
                line for line in log.read_text().splitlines() if " up " in line
            ]
            self.assertEqual(len(up_attempts), 2)
            self.assertIn("api=61001 web=61002", up_attempts[0])
            self.assertIn("api=61003 web=61004", up_attempts[1])


if __name__ == "__main__":
    unittest.main()
