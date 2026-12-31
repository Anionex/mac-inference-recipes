"""Materialize pinned OpenBMB sources without changing existing checkouts."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent
SOURCES = {
    "omni": ("llama.cpp-omni", "7908efa44f05ed5c2619e0386f8d86e3f8bfccb4", "baseline-full.patch"),
    "demo": ("MiniCPM-o-Demo", "1cd6e512756251bbb548564bae31547052ab6af6", "demo.patch"),
}

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def prepare(name, repo, revision, patch_name):
    parent = ROOT / "src"
    parent.mkdir(exist_ok=True)
    dst = parent / name
    patch = ROOT / "patches" / patch_name
    stamp = {"commit": revision, "patch": sha(patch)}
    additions = ROOT / "web/additions"
    if name == "demo":
        stamp["additions"] = {str(p.relative_to(additions)): sha(p) for p in sorted(additions.rglob("*")) if p.is_file()}
    if dst.exists():
        info = dst / ".recipe.json"
        if not info.is_file() or json.loads(info.read_text()) != stamp:
            raise SystemExit(f"Existing {dst} has different inputs. Move it aside before rebuilding.")
    else:
        with tempfile.TemporaryDirectory(dir=parent) as tmp:
            dest = Path(tmp) / "checkout"
            dest.mkdir()
            def git(*args):
                return subprocess.run(["git", *args], cwd=dest, check=True, timeout=600)
            git("init", "-q")
            git("remote", "add", "origin", f"https://github.com/OpenBMB/{repo}.git")
            git("fetch", "--depth=1", "--no-tags", "origin", revision)
            git("checkout", "--detach", revision)
            git("apply", "--check", str(patch))
            git("apply", str(patch))
            if name == "demo":
                shutil.copytree(additions, dest, dirs_exist_ok=True)
            (dest / ".recipe.json").write_text(json.dumps(stamp, indent=2))
            dest.rename(dst)
    expected = json.loads((ROOT/"patches/baseline.json").read_text()) if name == "omni" else stamp["additions"]
    for path, digest in expected.items():
        if sha(dst / path) != digest:
            raise SystemExit(f"Local source has changed: {dst/path}. No changes overwritten.")
    print(f"{repo} {revision} ready", flush=True)

if __name__ == "__main__":
    for key, params in SOURCES.items():
        prepare(key, *params)
