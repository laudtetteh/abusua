#!/usr/bin/env bash
set -euo pipefail

# One-time local identity migration for the Abusua rename.
# Run this script from the current checkout before starting a new Codex/Claude
# session. It intentionally does not touch historical Rig logs, session records,
# generated install baselines, or the copied MethodistCRM discovery corpus.

OLD_ROOT="/Users/beaconavenue/code/community-ops-platform"
NEW_ROOT="/Users/beaconavenue/code/abusua"
OLD_RIG="/Users/beaconavenue/.rig/projects/community-ops-platform"
NEW_RIG="/Users/beaconavenue/.rig/projects/abusua"

if [[ -e "$NEW_ROOT" ]]; then
  echo "Refusing to overwrite existing checkout: $NEW_ROOT" >&2
  exit 1
fi
if [[ -e "$NEW_RIG" ]]; then
  echo "Refusing to overwrite existing Rig project: $NEW_RIG" >&2
  exit 1
fi
if [[ ! -d "$OLD_ROOT/.git" ]]; then
  echo "Expected Git checkout not found: $OLD_ROOT" >&2
  exit 1
fi
if [[ ! -d "$OLD_RIG" ]]; then
  echo "Expected stealth Rig project not found: $OLD_RIG" >&2
  exit 1
fi

mv "$OLD_ROOT" "$NEW_ROOT"
mv "$OLD_RIG" "$NEW_RIG"

python3 - "$NEW_ROOT" "$NEW_RIG" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])
rig = Path(sys.argv[2])
old_root = "/Users/beaconavenue/code/community-ops-platform"
new_root = str(root)
old_rig = "/Users/beaconavenue/.rig/projects/community-ops-platform"
new_rig = str(rig)
old_repo_url = "github.com/laudtetteh/community-ops-platform"
new_repo_url = "github.com/laudtetteh/abusua"

def replace(path: Path, replacements: tuple[tuple[str, str], ...]) -> None:
    text = path.read_text()
    updated = text
    for before, after in replacements:
        updated = updated.replace(before, after)
    if updated != text:
        path.write_text(updated)
        print(f"updated {path}")

# These are live project/governance files. The hook tree is intentionally
# updated because its absolute paths must follow the checkout rename.
replace(root / ".rigpath", ((old_rig, new_rig),))
replace(root / "CLAUDE.md", (
    (old_root, new_root),
    (old_repo_url, new_repo_url),
    ("community-ops-platform/", "abusua/"),
    ("# community-ops-platform — project brain", "# Abusua — project brain"),
))
replace(root / ".claude/settings.json", ((old_root, new_root),))
replace(root / ".git/sourcetreeconfig", (("laudtetteh/community-ops-platform", "laudtetteh/abusua"),))

# Current Rig binding and current operational context. Historical snapshots,
# session archives, install baselines, and copied reference corpus are excluded.
replace(rig / "install-targets.json", ((old_root, new_root),))
replace(rig / ".rig-state.json", ((old_root, new_root), (old_rig, new_rig),
                                  ('"PROJECT_NAME":"community-ops-platform"',
                                   '"PROJECT_NAME":"abusua"')))
replace(rig / "memory/CONTEXT_SNAPSHOT.md", ((old_root, new_root),
                                             (old_repo_url, new_repo_url)))
replace(rig / "docs/architecture/ARCHITECTURE_SPIKE.md", (
    ("community-ops-platform issue #1", "Abusua issue #1"),
))

import subprocess
subprocess.run(["git", "-C", str(root), "remote", "set-url", "origin",
                "git@github.com:laudtetteh/abusua.git"], check=True)
print("updated Git origin")
print(f"Abusua checkout: {root}")
print(f"Abusua Rig project: {rig}")
PY

echo "Rename complete. Start the next session in: $NEW_ROOT"
