#!/usr/bin/env python3
"""Validate the plugin against the QGIS plugin repository rules and build the upload zip.

Usage (from the repository root):  python scripts/package.py [--out dist]
The zip contains one top-level folder (geobuildings_explorer/) and no compiled or hidden files.
"""
import argparse
import os
import re
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = "geobuildings_explorer"
SRC = os.path.join(ROOT, PLUGIN)
REQUIRED = ("name", "qgisMinimumVersion", "description", "about", "version", "author", "email", "repository")
LINKS = ("homepage", "tracker", "repository")
BAD_EXT = {".pyc", ".pyo", ".so", ".dll", ".dylib", ".pyd", ".exe", ".bat", ".sh", ".bin", ".o", ".a"}
MAX_BYTES = 25 * 1024 * 1024


def read_metadata(path):
    data = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if "=" in line and not line.lstrip().startswith(("#", "[")):
                key, _, value = line.partition("=")
                data[key.strip()] = value.strip()
    return data


def collect_files():
    files = []
    for folder, dirs, names in os.walk(SRC):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__" and not d.startswith("."))
        for name in sorted(names):
            if name.startswith(".") or os.path.splitext(name)[1].lower() in (".pyc", ".pyo"):
                continue
            files.append(os.path.join(folder, name))
    return files


def validate(files):
    errors = []
    rel = {os.path.relpath(f, SRC).replace(os.sep, "/") for f in files}
    for must in ("metadata.txt", "__init__.py", "LICENSE"):
        if must not in rel:
            errors.append("missing mandatory file: " + must)
    if errors:
        return errors, {}
    meta = read_metadata(os.path.join(SRC, "metadata.txt"))
    for key in REQUIRED:
        if not meta.get(key):
            errors.append("metadata: empty or missing '%s'" % key)
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_-]*$", PLUGIN):
        errors.append("folder name is not valid")
    if "plugin" in meta.get("name", "").lower() or "plugin" in PLUGIN:
        errors.append("name/folder must not repeat the word 'plugin'")
    if not re.match(r"^\d+(\.\d+)*$", meta.get("version", "")):
        errors.append("metadata: version should look like 1.2.3")
    if not re.match(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$", meta.get("email", "")):
        errors.append("metadata: email is not valid")
    for key in LINKS:
        if not meta.get(key, "").startswith("https://"):
            errors.append("metadata: '%s' must be an https link" % key)
    for key in ("description", "about", "changelog"):
        if re.search(r"https?://", meta.get(key, "")):
            errors.append("metadata: no links inside '%s' (only homepage, tracker, repository are allowed)" % key)
    for key in ("description", "about"):
        if re.search(r"[؀-ۿ]", meta.get(key, "")):
            errors.append("metadata: '%s' must be written in English" % key)
    if meta.get("icon") and "resources/icon.png" not in rel and meta["icon"] not in rel:
        errors.append("metadata: icon file not found")
    init = open(os.path.join(SRC, "__init__.py"), encoding="utf-8").read()
    if "def classFactory" not in init:
        errors.append("__init__.py has no classFactory")
    total = 0
    for f in files:
        name = os.path.relpath(f, SRC)
        total += os.path.getsize(f)
        if os.path.splitext(f)[1].lower() in BAD_EXT:
            errors.append("binary/compiled file not allowed: " + name)
        if f.endswith(".py"):
            try:
                compile(open(f, encoding="utf-8").read(), f, "exec")
            except SyntaxError as exc:
                errors.append("syntax error in %s: %s" % (name, exc))
    if total > MAX_BYTES:
        errors.append("package is larger than 25 MB")
    return errors, meta


def build(out_dir, files, version):
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, PLUGIN + ".zip")
    if os.path.exists(out):
        os.remove(out)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(f, os.path.join(PLUGIN, os.path.relpath(f, SRC)).replace(os.sep, "/"))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "dist"))
    args = ap.parse_args()
    files = collect_files()
    errors, meta = validate(files)
    if errors:
        print("NOT READY:")
        for e in errors:
            print("  -", e)
        return 1
    out = build(args.out, files, meta["version"])
    print("OK  version %s  %d files  %d KB  ->  %s" % (meta["version"], len(files), os.path.getsize(out) // 1024, out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
