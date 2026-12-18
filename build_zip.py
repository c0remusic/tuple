#!/usr/bin/env python3
"""Build site/tuple.zip — the downloadable Tuple device bundle.

Run from the repo root:  python build_zip.py
Then deploy site/tuple.zip via the tuple-site worktree (see CLAUDE.md).

Keep the device files validated in Max BEFORE rebuilding + deploying.
"""
import hashlib
import json
import os
import re
import subprocess
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT     = os.path.join(ROOT, "site", "tuple.zip")
OUT_MAC = os.path.join(ROOT, "site", "tuple-mac.zip")

# (name inside the zip, source path relative to repo root)
FILES = [
    ("Tuple/tuple.amxd",                          "device/tuple.amxd"),
    ("Tuple/tuple_chord_engine.js",                "device/tuple_chord_engine.js"),
    ("Tuple/tuple_live_key_observer.js",           "device/tuple_live_key_observer.js"),
    ("Tuple/tuple_midi_map.js",                    "device/tuple_midi_map.js"),
    ("Tuple/tuple_push2_spike.js",                 "device/tuple_push2_spike.js"),   # Push 2 (tuple_ prefix kills search-path collisions with old copies)
    ("Tuple/tuple_window_fit.js",                  "device/tuple_window_fit.js"),    # Le jweb suit la fenêtre redimensionnée — absent de cette liste jusqu'au 2026-09-15
    ("Tuple/tuple_dl.js",                          "device/tuple_dl.js"),            # Auto-updater download helper (node.script)
    ("Tuple/ui/tuple_ui.html",                     "device/ui/tuple_ui.html"),
    ("Tuple/ui/fonts/SpaceGrotesk-Variable.woff2", "device/ui/fonts/SpaceGrotesk-Variable.woff2"),
    ("Tuple/ui/fonts/Syne-Variable.woff2",         "device/ui/fonts/Syne-Variable.woff2"),
    ("Tuple/ui/fonts/JetBrainsMono-Variable.woff2","device/ui/fonts/JetBrainsMono-Variable.woff2"),
    # Refonte faceplate 2026-09-09 : Chakra Petch (encre) + Michroma (marque), OFL.
    ("Tuple/ui/fonts/ChakraPetch-400.woff2","device/ui/fonts/ChakraPetch-400.woff2"),
    ("Tuple/ui/fonts/ChakraPetch-500.woff2","device/ui/fonts/ChakraPetch-500.woff2"),
    ("Tuple/ui/fonts/ChakraPetch-600.woff2","device/ui/fonts/ChakraPetch-600.woff2"),
    ("Tuple/ui/fonts/ChakraPetch-700.woff2","device/ui/fonts/ChakraPetch-700.woff2"),
    ("Tuple/ui/fonts/Michroma-Regular.woff2","device/ui/fonts/Michroma-Regular.woff2"),
    ("Tuple/Tuple Manual.pdf",                     "manual/Tuple-Manual.pdf"),
]

CMD_SRC = os.path.join(ROOT, "installer", "Install Tuple.command")

def sha256_file(path):
    """SHA256 hex digest of a file, streamed (safe for large binaries)."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def write_sha256_sidecar(path):
    """Writes <path>.sha256 next to the file (plain hex digest, no filename —
    matches the format tuple_dl.js expects). Used for release integrity checks
    (see docs/decisions.md § auto-updater checksum verification)."""
    digest = sha256_file(path)
    sidecar = path + ".sha256"
    with open(sidecar, "w", encoding="utf-8") as f:
        f.write(digest)
    print("  sha256 " + digest + "  -> " + sidecar)
    return digest


def inplace_from(version, root=ROOT):
    """Oldest installed version from which an in-place update to `version` is safe.

    In place = new JS on the installed .amxd (Windows cannot replace the locked patch),
    so it is safe only from a release that shipped the SAME .amxd as this build. That is
    the earliest tag of the trailing run of release tags whose device/tuple.amxd blob
    equals the working-tree one. Walking down from the newest tag and stopping at the
    first difference (rather than taking the earliest match anywhere) keeps a patch that
    changed and later changed back from vouching for the releases in between.
    No matching tag (the .amxd changed since the last release) -> `version` itself.
    Returns None when git is unavailable or fails: the field is then omitted and the UI
    falls back to requires_reinstall."""
    def git(*args):
        return subprocess.run(["git"] + list(args), cwd=root, capture_output=True,
                              text=True, check=True).stdout.strip()
    try:
        courant = git("hash-object", os.path.join("device", "tuple.amxd"))
        tags = [t for t in git("tag", "-l", "v*.*.*").split()
                if re.fullmatch(r"v\d+\.\d+\.\d+", t)]
    except (OSError, subprocess.CalledProcessError):
        return None
    tags.sort(key=lambda t: tuple(int(x) for x in t[1:].split(".")), reverse=True)
    plus_ancien = None
    for t in tags:
        try:
            blob = git("rev-parse", "--verify", "--quiet", t + ":device/tuple.amxd")
        except subprocess.CalledProcessError:
            break                      # tag without the .amxd: the run stops here
        if blob != courant:
            break
        plus_ancien = t[1:]
    return plus_ancien or version


missing = [src for _, src in FILES if not os.path.exists(os.path.join(ROOT, src))]
if not os.path.exists(CMD_SRC):
    missing.append("installer/Install Tuple.command")
if missing:
    raise SystemExit("MISSING source file(s):\n  " + "\n  ".join(missing))


def sync_version():
    """SINGLE SOURCE OF TRUTH = the VERSION file. Propagate it to every spot that shows
    the version, so a release = edit VERSION only, then run this script. No more 5-place
    hand-editing / device<->site drift."""
    ver = open(os.path.join(ROOT, "VERSION"), encoding="utf-8").read().strip()
    # critical=True targets drive the in-device auto-updater (engine + UI version
    # strings) — a silently-missed anchor there can ship a release with a stale
    # version and desync the updater (see docs/decisions.md, release-amxd-requires-
    # reinstall). Site/installer targets stay WARN-only: cosmetic, not update-critical.
    # 4th field = EXPECTED occurrence count. count=1 silently skipped the macOS
    # download badge for two releases running (site/index.html has TWO
    # "&middot; vX.Y.Z" badges, Windows + macOS): the second stayed on the old
    # version with no warning, and the v1.4.2 backport had to fix it by hand.
    # Every target now replaces ALL matches and FAILS LOUDLY when the count on
    # disk is not the expected one — a sister occurrence appearing or vanishing
    # must break the build, not ship half-synced.
    targets = [
        ("device/tuple_chord_engine.js",  r'(var TUPLE_VERSION = ")[^"]*(";)', True, 1),
        ("device/ui/tuple_ui.html",   r'(var LOCAL_VERSION = ")[^"]*(";)', True, 1),
        ("device/ui/tuple_ui.html", r'(<div class="ib-label">Version</div><div class="ib-val">)[^<]*(</div>)', False, 1),
        ("site/index.html",         r'(&middot; v)[0-9][0-9.]*(</span>)', False, 2),
        # La case VERSION du hero-façade (redesign 2026-09-18) : <span class="cv">v1.5.0</span>
        ("site/index.html",         r'(<span class="cv">v)[0-9][0-9.]*(</span>)', False, 1),
        ("site/index.html",         r'("softwareVersion": ")[^"]*(",)', False, 1),
        ("site/manual/index.html",  r'(<div>Version<b>v)[0-9][0-9.]*(</b></div>)', False, 1),
        ("installer/tuple.iss",     r'(#define AppVersion ")[^"]*(")', False, 1)
    ]
    for rel, pat, critical, expected in targets:
        p = os.path.join(ROOT, rel)
        if not os.path.exists(p):
            if critical:
                raise SystemExit("FATAL: critical version target missing: " + rel)
            print("  SKIP: %s (not in device repo)" % rel)
            continue
        s = open(p, encoding="utf-8").read()
        ns, n = re.subn(pat, r'\g<1>' + ver + r'\g<2>', s)
        if n != expected:
            msg = "version anchor count in %s: found %d, expected %d" % (rel, n, expected)
            if critical or n == 0:
                raise SystemExit("FATAL: " + msg + " — a target drifted; syncing would ship a half-updated version")
            print("  WARN: " + msg)
        if n and ns != s:
            with open(p, "w", encoding="utf-8", newline="") as f:
                f.write(ns)
            print("  synced %s -> %s (%d site(s))" % (rel, ver, n))
    return ver


VERSION = sync_version()

# La demo du site est generee depuis le device : apres la synchro de version, jamais avant.
# Absent de l'export public, tools/demo ne bloque pas un build depuis ce depot.
DEMO_BUILDER = os.path.join(ROOT, "tools", "demo", "construit-demo.mjs")
if os.path.exists(DEMO_BUILDER):
    subprocess.run(["node", DEMO_BUILDER, os.path.join(ROOT, "site", "demo.html")], check=True, cwd=ROOT)
else:
    print("  SKIP: demo rebuild (tools/demo/construit-demo.mjs absent — public export)")
print("VERSION (single source) = " + VERSION)

# version.json — uploaded as a separate release asset next to tuple.zip. The device
# UI fetches it (checkForUpdates) to decide in-place update vs installer.
# requires_reinstall defaults to False; flip it to True for a release whose .amxd
# changed structurally (Windows can't replace the locked .amxd in place).
REQUIRES_REINSTALL = os.environ.get("TUPLE_REQUIRES_REINSTALL", "0") == "1"
# requires_reinstall only describes the step from the previous release. inplace_from is
# cumulative: a user who skipped an .amxd-changing release compares it to their own
# version (see inplace_from above). Omitted when git cannot tell.
VERSION_INFO = {"version": VERSION, "requires_reinstall": REQUIRES_REINSTALL}
INPLACE_FROM = inplace_from(VERSION)
if INPLACE_FROM is not None:
    VERSION_INFO["inplace_from"] = INPLACE_FROM
VERSION_JSON = os.path.join(ROOT, "site", "version.json")
os.makedirs(os.path.dirname(VERSION_JSON), exist_ok=True)  # site/ is local-only (device-only repo) -> absent on CI checkout
with open(VERSION_JSON, "w", encoding="utf-8") as f:
    json.dump(VERSION_INFO, f)
print("generated " + VERSION_JSON + "  (requires_reinstall=%s, inplace_from=%s)"
      % (REQUIRES_REINSTALL, INPLACE_FROM if INPLACE_FROM is not None else "omitted, git unavailable"))

# Distribution = UNFROZEN .amxd + loose .js + ui/ folder (kept together). The device
# self-locates the UI via chord_engine.js's loadbang, which builds a cross-platform
# file:// URL (Windows C:/… -> file:///C:/… ; macOS /Users/… -> file:///Users/…).

os.makedirs(os.path.dirname(OUT), exist_ok=True)
VERSION_JSON_CONTENT = json.dumps(VERSION_INFO)

# tuple.zip — plain device files only (auto-updater included, no installer scripts)
with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
    for arc, src in FILES:
        z.write(os.path.join(ROOT, src), arc)
    z.writestr("Tuple/version.json", VERSION_JSON_CONTENT)

print("built " + OUT)
with zipfile.ZipFile(OUT) as z:
    for info in z.infolist():
        print("  %8d  %s" % (info.file_size, info.filename))
write_sha256_sidecar(OUT)

# tuple-mac.zip — macOS installer: Install Tuple.command + Tuple/ folder
with zipfile.ZipFile(OUT_MAC, "w", zipfile.ZIP_DEFLATED) as z:
    for arc, src in FILES:
        z.write(os.path.join(ROOT, src), arc)
    z.writestr("Tuple/version.json", VERSION_JSON_CONTENT)
    zi = zipfile.ZipInfo("Install Tuple.command")
    # create_system MUST be 3 (Unix) or macOS ignores the mode bits and the .command
    # extracts WITHOUT the exec bit -> "could not be executed: access privileges".
    # On Windows, zipfile defaults create_system to 0 (FAT) -> the 0o755 is silently dropped.
    zi.create_system = 3                        # Unix host
    zi.external_attr = (0o100755) << 16         # S_IFREG | rwxr-xr-x
    zi.compress_type = zipfile.ZIP_DEFLATED
    with open(CMD_SRC, "rb") as f:
        z.writestr(zi, f.read())

print("built " + OUT_MAC)
with zipfile.ZipFile(OUT_MAC) as z:
    for info in z.infolist():
        print("  %8d  %s" % (info.file_size, info.filename))
    # Hard guard: the .command must extract as executable on macOS, whatever OS built the
    # zip. Fail loudly here (on the build machine — often Windows) rather than shipping a
    # broken installer that only fails on the user's Mac.
    _cmd = next(i for i in z.infolist() if i.filename == "Install Tuple.command")
    if _cmd.create_system != 3 or not ((_cmd.external_attr >> 16) & 0o111):
        raise SystemExit(
            "FATAL: 'Install Tuple.command' is not executable in tuple-mac.zip "
            "(create_system=%d, mode=%s). macOS would refuse to run it."
            % (_cmd.create_system, oct((_cmd.external_attr >> 16) & 0o7777))
        )
    # CRLF guard: a Windows-style \r in the shebang line makes macOS bash fail with
    # "bad interpreter: /bin/bash^M". .gitattributes (eol=lf) normally prevents it, but
    # guard the actual bytes too — if .gitattributes ever changes, fail here, not on a Mac.
    _cmd_bytes = z.read("Install Tuple.command")
    if b"\r" in _cmd_bytes:
        raise SystemExit(
            "FATAL: 'Install Tuple.command' contains CR (CRLF) bytes — macOS bash would "
            "fail with 'bad interpreter: /bin/bash^M'. Re-checkout with LF (see .gitattributes)."
        )
    print("  guard OK: Install Tuple.command is Unix-executable (create_system=3, +x) and LF-only")
write_sha256_sidecar(OUT_MAC)
