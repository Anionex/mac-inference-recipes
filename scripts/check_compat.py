"""Check the original Qwen4 Git blobs and executable bits in both layouts."""
from pathlib import Path
import subprocess

root = Path(__file__).resolve().parents[1]
original = "c891545d1c9fb1fef77646e57be45b2bd90cb76d"

def entries(*cmd):
    data = subprocess.check_output(["git", *cmd, "-z"], cwd=root)
    for item in data.decode().split("\0"):
        if item:
            fields, path = item.split("\t", 1)
            yield path, fields.split()

index = {p: (mode, sha) for p, (mode, sha, _) in entries("ls-files", "-s")}
failures = []
checked = 0
for path, (mode, _, sha) in entries("ls-tree", "-r", original):
    for prefix in ("", "models/qwen4-35b-a3b/"):
        if path == "README.md" or (prefix and path == "docs/index.md"):
            continue
        if index.get(prefix + path) != (mode, sha):
            failures.append(prefix + path)
        checked += 1

if failures:
    raise SystemExit("Review compatibility changes to:\n" + "\n".join(failures))
print(f"Verified {checked} paths against {original[:8]} (contents and file modes).")
