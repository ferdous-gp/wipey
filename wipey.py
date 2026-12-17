#!/usr/bin/env python3
"""wipey - find and clear what fills your Mac's disk. Terminal only, no installs.

  wipey              scan everything quick, then clean group by group (asks first)
  wipey scan         report only, change nothing
  wipey status       free space in one line
  wipey lens [path]  biggest folders inside a path (default: home)
  wipey dev | ai | caches | installers | trash    one group
  wipey large [--min 500]    big files in your home folder (MB)
  wipey dupes        identical files in Desktop, Documents, Downloads, Pictures, Movies, Music
  add --dry-run to any command to see what would happen without changing anything
"""
import os, sys, subprocess, shutil, hashlib, plistlib, time, re, glob

HOME = os.path.expanduser("~")
DRY = False
DENIED = False
TTY = sys.stdout.isatty()
os.environ["PATH"] = os.pathsep.join([HOME + "/.orbstack/bin", "/opt/homebrew/bin", "/usr/local/bin", os.environ.get("PATH", "/usr/bin:/bin")])


def c(code, s):
    return "\033[%sm%s\033[0m" % (code, s) if TTY else s

def bold(s): return c("1", s)
def dim(s): return c("2", s)
def green(s): return c("32", s)
def red(s): return c("31", s)
def yellow(s): return c("33", s)


def fmt(b):
    if b < 1e6: return "%d KB" % max(1, round(b / 1e3)) if b > 0 else "0 KB"
    if b < 1e9: return "%d MB" % round(b / 1e6)
    return "%.1f GB" % (b / 1e9)

def tilde(p):
    return "~" + p[len(HOME):] if p.startswith(HOME) else p

def H(p):
    return os.path.join(HOME, p[2:]) if p.startswith("~/") else p

def ago(ts):
    d = int((time.time() - ts) / 86400)
    if d < 1: return "today"
    if d < 60: return "%d days ago" % d
    if d < 730: return "%d months ago" % round(d / 30)
    return "%d years ago" % round(d / 365)

def progress(msg):
    if TTY:
        sys.stdout.write("\r\033[K" + dim(msg[:100])); sys.stdout.flush()

def done_progress():
    if TTY:
        sys.stdout.write("\r\033[K"); sys.stdout.flush()

def run(args, timeout=600):
    try:
        r = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except Exception as e:
        return 1, "", str(e)

def du_many(paths):
    """Disk usage in bytes for each path (du -sk)."""
    global DENIED
    out = {}
    paths = [p for p in paths if os.path.lexists(p)]
    for i in range(0, len(paths), 100):
        _, so, se = run(["du", "-sk"] + paths[i:i + 100], timeout=1800)
        if "not permitted" in se: DENIED = True
        for line in so.splitlines():
            k, _, p = line.partition("\t")
            if k.strip().isdigit(): out[p] = int(k) * 1024
    return out

def subdirs(p):
    try:
        return [e.path for e in os.scandir(p) if e.is_dir(follow_symlinks=False)]
    except PermissionError:
        global DENIED
        DENIED = True
        return []
    except OSError:
        return []

PRUNE_EXT = (".app", ".photoslibrary", ".musiclibrary", ".tvlibrary", ".fcpbundle")

def walk(root, maxdepth=12, skip_names=(), stop_at=None):
    """Yield DirEntry for everything under root. Hidden items, app bundles and media libraries are not entered.
    stop_at(name) -> True yields that directory but does not go inside."""
    stack = [(root, 0)]
    while stack:
        d, depth = stack.pop()
        try:
            ents = list(os.scandir(d))
        except OSError:
            continue
        for e in ents:
            n = e.name
            if n.startswith(".") or n in skip_names or n.endswith(PRUNE_EXT): continue
            try:
                isdir = e.is_dir(follow_symlinks=False)
            except OSError:
                continue
            if isdir:
                if stop_at and stop_at(n):
                    yield e
                elif depth + 1 < maxdepth:
                    stack.append((e.path, depth + 1))
            elif e.is_file(follow_symlinks=False):
                yield e

def item(group, name, size, note, rec, how, path=None, cmd=None):
    return {"group": group, "name": name, "size": size, "note": note, "rec": rec, "how": how, "path": path, "cmd": cmd}

# ---------------------------------------------------------------- scanners

DEV = [
    ("~/Library/Developer/Xcode/DerivedData", "Xcode DerivedData", "Xcode rebuilds it", 1),
    ("~/Library/Developer/Xcode/iOS DeviceSupport", "iOS DeviceSupport", "re-created when you connect a device", 1),
    ("~/Library/Developer/Xcode/watchOS DeviceSupport", "watchOS DeviceSupport", "", 1),
    ("~/Library/Developer/Xcode/Archives", "Xcode Archives", "old archived builds; keep any you may re-submit", 0),
    ("~/Library/Developer/CoreSimulator/Caches", "Simulator caches", "", 1),
    ("~/Library/Developer/CoreSimulator/Devices", "iOS Simulators", "all simulators and their data", 0),
    ("~/.gradle/caches", "Gradle caches", "re-downloads on next build", 1),
    ("~/.gradle/wrapper/dists", "Gradle wrapper versions", "re-downloads on next build", 1),
    ("~/.gradle/daemon", "Gradle daemon logs", "", 1),
    ("~/.android/avd", "Android emulators", "emulator disk images; remove only unused ones", 0),
    ("~/.android/cache", "Android tools cache", "", 1),
    ("~/Library/Android/sdk/system-images", "Android system images", "re-download from SDK Manager", 0),
    ("~/.m2/repository", "Maven repository", "re-downloads on next build", 1),
    ("~/.npm/_cacache", "npm cache", "", 1),
    ("~/.npm/_npx", "npx cache", "", 1),
    ("~/.nvm/.cache", "nvm download cache", "", 1),
    ("~/Library/Caches/Yarn", "Yarn cache", "", 1),
    ("~/Library/pnpm/store", "pnpm store", "", 1),
    ("~/Library/Caches/pip", "pip cache", "", 1),
    ("~/Library/Caches/Homebrew", "Homebrew downloads", "", 1),
    ("~/go/pkg/mod", "Go module cache", "re-downloads on next go build", 1),
    ("~/Library/Caches/go-build", "Go build cache", "", 1),
    ("~/Library/Caches/CocoaPods", "CocoaPods cache", "", 1),
    ("~/Library/Caches/JetBrains", "JetBrains IDE caches", "", 1),
    ("~/Library/Caches/Google/AndroidStudio*", "Android Studio caches", "", 1),
    ("~/Library/Application Support/Code/Cache", "VS Code cache", "", 1),
    ("~/Library/Application Support/Code/CachedData", "VS Code cached data", "", 1),
    ("~/Library/Application Support/Code/CachedExtensionVSIXs", "VS Code extension downloads", "", 1),
    ("~/Library/Application Support/Cursor/Cache", "Cursor cache", "", 1),
    ("~/Library/Application Support/Cursor/CachedData", "Cursor cached data", "", 1),
    ("~/Library/Caches/ms-playwright", "Playwright browsers", "npx playwright install brings them back", 0),
    ("~/.cache/puppeteer", "Puppeteer browsers", "", 1),
]
DEV_OWNED = {"Yarn", "pip", "Homebrew", "go-build", "CocoaPods", "JetBrains", "ms-playwright", "Google"}

def scan_dev():
    items = []
    progress("Developer junk: measuring caches…")
    expanded = []
    for pat, name, note, rec in DEV:
        for p in (glob.glob(H(pat)) if "*" in pat else [H(pat)]):
            expanded.append((p, name if "*" not in pat else name + " (" + os.path.basename(p) + ")", note, rec))
    sizes = du_many([e[0] for e in expanded])
    for p, name, note, rec in expanded:
        b = sizes.get(p, 0)
        if b > 5e6:
            items.append(item("Caches & build data", name, b, note or tilde(p), bool(rec), "rm", p))
    # Node versions
    vdir = H("~/.nvm/versions/node")
    vers = subdirs(vdir)
    if vers:
        node = shutil.which("node")
        cur = os.path.realpath(node) if node else ""
        alias = ""
        try:
            alias = open(H("~/.nvm/alias/default")).read().strip().lstrip("v")
        except OSError:
            pass
        sizes = du_many(vers)
        for p in sorted(vers):
            v = os.path.basename(p)
            used = cur.startswith(p + os.sep) or (alias and alias[0].isdigit() and v.lstrip("v").startswith(alias))
            items.append(item("Node versions (nvm)", "Node " + v + (" (in use, keep)" if used else ""), sizes.get(p, 0),
                              "nvm install brings a version back", False, "rm", p))
    # node_modules
    progress("Developer junk: looking for node_modules in your projects…")
    nms = [e.path for e in walk(HOME, maxdepth=7, skip_names=("Library", "node_modules"), stop_at=None) if False]
    stack_hits = []
    for e in walk(HOME, maxdepth=7, skip_names=("Library",), stop_at=lambda n: n == "node_modules"):
        if e.name == "node_modules" and e.is_dir(follow_symlinks=False):
            stack_hits.append(e.path)
    sizes = du_many(stack_hits)
    for p in stack_hits:
        b = sizes.get(p, 0)
        if b < 10e6: continue
        proj = os.path.dirname(p)
        try:
            mt = os.stat(proj).st_mtime
        except OSError:
            mt = time.time()
        old = time.time() - mt > 90 * 86400
        items.append(item("node_modules in projects", os.path.basename(proj) + "/node_modules", b,
                          tilde(proj) + " · project changed " + ago(mt) + " · npm install restores it", old, "rm", p))
    # Docker
    if shutil.which("docker"):
        progress("Developer junk: asking Docker what it can free…")
        code, so, _ = run(["docker", "system", "df", "--format", "{{.Type}}\t{{.Reclaimable}}"], timeout=25)
        rec = 0
        if code == 0:
            for line in so.splitlines():
                rec += human(line.partition("\t")[2].split(" ")[0])
        if rec > 5e6:
            items.append(item("Docker / OrbStack", "Unused containers, images, build cache", rec,
                              "runs: docker system prune -f (volumes and tagged images stay; estimate)", False, "cmd",
                              cmd=["docker", "system", "prune", "-f"]))
    return items

def human(s):
    m = re.match(r"([\d.]+)\s*([kKMGT]?)i?B", s or "")
    if not m: return 0
    return float(m.group(1)) * {"": 1, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9, "T": 1e12}[m.group(2)]

def scan_ai():
    items = []
    progress("AI models: checking Ollama, Hugging Face, LM Studio…")
    rows = []
    if shutil.which("ollama"):
        code, so, _ = run(["ollama", "list"], timeout=20)
        if code == 0: rows = so.splitlines()[1:]
    for r in rows:
        cols = re.split(r"\s{2,}", r.strip())
        if len(cols) >= 3:
            items.append(item("Ollama models", cols[0], human(cols[2]), "changed " + (cols[3] if len(cols) > 3 else "?") + " · runs: ollama rm",
                              False, "cmd", cmd=["ollama", "rm", cols[0]]))
    if not rows:
        p = H("~/.ollama/models")
        b = du_many([p]).get(p, 0)
        if b > 5e6:
            items.append(item("Ollama models", "All Ollama models", b, "Ollama isn't running, so models can't be listed one by one. Start it and rescan to pick.", False, "rm", p))
    hub = [p for p in subdirs(H("~/.cache/huggingface/hub")) if re.search(r"/(models|datasets|spaces)--[^/]+$", p)]
    sizes = du_many(hub)
    for p in hub:
        b = sizes.get(p, 0)
        if b > 5e6:
            n = os.path.basename(p)
            items.append(item("Hugging Face cache", re.sub(r"^(models|datasets|spaces)--", "", n).replace("--", "/"), b,
                              n.split("--")[0][:-1] + " · re-downloads when code asks for it", False, "rm", p))
    other = [("~/.lmstudio/models", "LM Studio models"), ("~/.cache/lm-studio/models", "LM Studio models (old location)"),
             ("~/Library/Application Support/Jan/data/models", "Jan models"), ("~/.cache/whisper", "Whisper models"),
             ("~/.cache/torch", "PyTorch hub cache"), ("~/Library/Application Support/nomic.ai/GPT4All", "GPT4All models"),
             ("~/.cache/gpt4all", "GPT4All models")]
    sizes = du_many([H(o[0]) for o in other])
    for pat, name in other:
        b = sizes.get(H(pat), 0)
        if b > 5e6: items.append(item("Other local AI", name, b, pat, False, "rm", H(pat)))
    return items

def scan_caches():
    items = []
    for root, group, skip in (("~/Library/Caches", "App caches", DEV_OWNED), ("~/Library/Logs", "Logs", ()),
                              ("~/.cache", "Command-line tool caches", {"huggingface", "lm-studio", "whisper", "torch", "puppeteer", "gpt4all"})):
        r = H(root)
        if not os.path.isdir(r): continue
        progress("Caches & logs: measuring " + root + "…")
        try:
            kids = [e.path for e in os.scandir(r) if e.name not in skip]
        except OSError:
            continue
        sizes = du_many(kids)
        for p in kids:
            b = sizes.get(p, 0)
            n = os.path.basename(p)
            if b > 5e6:
                items.append(item(group, n, b, "apps rebuild it; quit the app first" if group == "App caches" else tilde(p),
                                  not n.startswith("com.apple."), "rm", p))
    progress("Caches & logs: looking for iOS backups…")
    bk = subdirs(H("~/Library/Application Support/MobileSync/Backup"))
    sizes = du_many(bk)
    for p in bk:
        name = "Device backup"
        try:
            with open(os.path.join(p, "Info.plist"), "rb") as f:
                name = plistlib.load(f).get("Device Name", name)
        except Exception:
            pass
        try:
            when = ago(os.stat(p).st_mtime)
        except OSError:
            when = "?"
        items.append(item("iOS & iPadOS backups", str(name), sizes.get(p, 0), "backed up " + when + " · only if you have a newer or iCloud backup", False, "trash", p))
    md = H("~/Library/Containers/com.apple.mail/Data/Library/Mail Downloads")
    b = du_many([md]).get(md, 0)
    if b > 5e6:
        items.append(item("Mail", "Mail attachment downloads", b, "copies of attachments you opened; originals stay in your mail", True, "rm", md))
    return items

def installed_ids():
    ids = set()
    pats = ["/Applications/*.app", "/Applications/*/*.app", HOME + "/Applications/*.app", "/System/Applications/*.app",
            "/System/Applications/Utilities/*.app", "/System/Library/CoreServices/*.app"]
    for pat in pats:
        for app in glob.glob(pat):
            try:
                with open(os.path.join(app, "Contents", "Info.plist"), "rb") as f:
                    i = plistlib.load(f).get("CFBundleIdentifier")
                if i: ids.add(i.lower())
            except Exception:
                pass
    return ids

def scan_installers():
    items = []
    progress("Installers & leftovers: looking for old installers…")
    for d in ("Downloads", "Desktop", "Documents"):
        for e in walk(os.path.join(HOME, d), maxdepth=5, skip_names=("node_modules",)):
            if e.name.lower().endswith((".dmg", ".pkg", ".mpkg", ".xip", ".iso")):
                try:
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                if st.st_size > 1e6:
                    items.append(item("Installers", e.name, st.st_size, tilde(os.path.dirname(e.path)) + " · " + ago(st.st_mtime),
                                      not e.name.lower().endswith(".iso"), "trash", e.path))
    progress("Installers & leftovers: checking which apps are installed…")
    ids = installed_ids()
    if len(ids) >= 10:
        vendors = {".".join(i.split(".")[:2]) for i in ids}
        cands = []
        for r in ("Containers", "Application Support", "Caches", "Saved Application State", "HTTPStorages", "WebKit", "Preferences"):
            root = os.path.join(HOME, "Library", r)
            try:
                ents = list(os.scandir(root))
            except OSError:
                continue
            for e in ents:
                n = re.sub(r"\.(savedState|plist|binarycookies)$", "", e.name)
                lo = n.lower()
                if not re.match(r"^[a-z0-9-]+(\.[a-z0-9_-]+){2,}$", lo): continue
                if lo.startswith(("com.apple.", "group.", "systemgroup.", "apple.")): continue
                if ".".join(lo.split(".")[:2]) in vendors: continue
                cands.append((e.path, n, r))
        sizes = du_many([c0[0] for c0 in cands])
        for p, n, r in cands:
            b = sizes.get(p, 0)
            if b > 1e6:
                items.append(item("Possible leftovers from removed apps", n, b, "in Library/" + r + " · no installed app from this maker found", False, "trash", p))
    return items

def scan_trash():
    progress("Trash: measuring…")
    p = H("~/.Trash")
    b = du_many([p]).get(p, 0)
    if b > 4096 * 4:
        return [item("Trash", "Empty the Trash", b, "permanently deletes everything in it; cannot be undone", True, "empty")]
    return []

def scan_large(min_mb=500):
    items = []
    n = 0
    for e in walk(HOME, maxdepth=14, skip_names=("Library", "node_modules")):
        n += 1
        if n % 20000 == 0: progress("Large files: checked %d files…" % n)
        try:
            st = e.stat(follow_symlinks=False)
        except OSError:
            continue
        if st.st_size >= min_mb * 1e6:
            b = getattr(st, "st_blocks", 0) * 512 or st.st_size
            items.append(item("Files over %d MB, biggest first" % min_mb, e.name, min(b, st.st_size) if b else st.st_size,
                              tilde(os.path.dirname(e.path)) + " · changed " + ago(st.st_mtime), False, "trash", e.path))
    items.sort(key=lambda i: -i["size"])
    return items

def md5(path, limit=None):
    h = hashlib.md5()
    with open(path, "rb") as f:
        left = limit
        while True:
            chunk = f.read(1 << 20 if left is None else min(1 << 20, left))
            if not chunk: break
            h.update(chunk)
            if left is not None:
                left -= len(chunk)
                if left <= 0: break
    return h.hexdigest()

def scan_dupes():
    by_size = {}
    for d in ("Desktop", "Documents", "Downloads", "Pictures", "Movies", "Music"):
        progress("Duplicates: listing ~/" + d + "…")
        for e in walk(os.path.join(HOME, d), maxdepth=12, skip_names=("node_modules",)):
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            if st.st_size > 1e6:
                by_size.setdefault(st.st_size, []).append((e.path, st.st_mtime))
    cands = [(z, g) for z, g in by_size.items() if len(g) > 1]
    groups = {}
    total = sum(len(g) for _, g in cands)
    k = 0
    for z, g in cands:
        heads = {}
        for p, m in g:
            k += 1
            progress("Duplicates: comparing %d of %d same-size files…" % (k, total))
            try:
                heads.setdefault(md5(p, 1 << 20), []).append((p, m))
            except OSError:
                pass
        for hg in heads.values():
            if len(hg) < 2: continue
            for p, m in hg:
                try:
                    groups.setdefault((z, md5(p)), []).append((p, m))
                except OSError:
                    pass
    items = []
    for (z, _), g in sorted(groups.items(), key=lambda kv: -kv[0][0] * (len(kv[1]) - 1)):
        if len(g) < 2: continue
        g.sort(key=lambda x: x[1])
        label = "%s · %d copies · %s each" % (os.path.basename(g[0][0]), len(g), fmt(z))
        for i, (p, m) in enumerate(g):
            items.append(item(label, os.path.basename(p), z, tilde(os.path.dirname(p)) + (" · oldest copy, kept by default" if i == 0 else ""), i > 0, "trash", p))
    return items

GROUPS = [("dev", "Developer junk", scan_dev), ("ai", "AI models", scan_ai), ("caches", "Caches & logs", scan_caches),
          ("installers", "Installers & leftovers", scan_installers), ("trash", "Trash", scan_trash)]

# ---------------------------------------------------------------- cleaning

def depth_below_home(p):
    rp = os.path.abspath(p)
    if not rp.startswith(HOME + os.sep): return 0
    return rp[len(HOME):].count(os.sep)

def rm(p):
    if depth_below_home(p) < 2: raise RuntimeError("refusing to delete outside or at the top of your home folder")
    if DRY: return
    if os.path.islink(p) or os.path.isfile(p): os.remove(p)
    else: shutil.rmtree(p)

OSA_TRASH = """on run argv
set l to {}
repeat with p in argv
set end of l to (POSIX file (contents of p) as alias)
end repeat
tell application "Finder" to delete l
end run"""

def to_trash(paths):
    """Move to the Trash through Finder (keeps Put Back); falls back to moving into ~/.Trash. Returns {path: error}."""
    errs = {}
    paths = [p for p in paths if depth_below_home(p) >= 1 or errs.update({p: "outside your home folder"})]
    if DRY: return errs
    for i in range(0, len(paths), 40):
        chunk = paths[i:i + 40]
        code = 1
        if shutil.which("osascript"):
            code, _, _ = run(["osascript", "-e", OSA_TRASH] + chunk, timeout=900)
        if code != 0:
            for p in chunk:
                if not os.path.lexists(p): continue
                try:
                    dest = os.path.join(HOME, ".Trash", os.path.basename(p))
                    if os.path.lexists(dest): dest += time.strftime(" %H.%M.%S")
                    shutil.move(p, dest)
                except Exception as e:
                    errs[p] = str(e)
    return errs

def clean(chosen):
    freed = trashed = 0
    fails = []
    tr = [i for i in chosen if i["how"] == "trash"]
    errs = to_trash([i["path"] for i in tr])
    for i in tr:
        if i["path"] in errs: fails.append((i, errs[i["path"]]))
        else: trashed += i["size"]
    for i in chosen:
        try:
            if i["how"] == "rm":
                progress("Deleting " + i["name"] + "…")
                rm(i["path"]); freed += i["size"]
            elif i["how"] == "cmd":
                progress("Running " + " ".join(i["cmd"]) + "…")
                if not DRY:
                    code, so, se = run(i["cmd"], timeout=1800)
                    if code != 0: raise RuntimeError((se or so).strip().splitlines()[-1] if (se or so).strip() else "exit %d" % code)
                freed += i["size"]
            elif i["how"] == "empty":
                progress("Emptying the Trash…")
                if not DRY:
                    code, _, se = run(["osascript", "-e", 'tell application "Finder" to empty trash'], timeout=1800)
                    if code != 0: raise RuntimeError(se.strip() or "Finder refused")
                freed += i["size"]
        except Exception as e:
            fails.append((i, str(e)))
    done_progress()
    pre = "[dry run] would have " if DRY else ""
    if freed: print(green("  %sfreed about %s" % (pre, fmt(freed))))
    if trashed: print(green("  %smoved %s to the Trash" % (pre, fmt(trashed))) + " — run " + bold("wipey trash") + " to get the space back")
    for i, e in fails: print(red("  couldn't clean %s: %s" % (i["name"], e)))
    return freed, trashed

# ---------------------------------------------------------------- interface

def disk():
    for p in ("/System/Volumes/Data", "/"):
        try:
            u = shutil.disk_usage(p)
            return u.total, u.free
        except OSError:
            pass
    return 0, 0

def status():
    total, free = disk()
    print("%s free of %s  (%d%% used)" % (bold(fmt(free)), fmt(total), round((total - free) / total * 100) if total else 0))

def show(items, limit=60):
    last = None
    for n, i in enumerate(items[:limit], 1):
        if i["group"] != last:
            last = i["group"]
            gs = sum(x["size"] for x in items if x["group"] == last)
            print("\n  " + bold(last) + dim("  " + fmt(gs)))
        mark = green("*") if i["rec"] else " "
        print("  %s%3d  %9s  %s" % (mark, n, fmt(i["size"]), i["name"]))
        if i["note"]: print("                  " + dim(i["note"]))
    if len(items) > limit:
        print(dim("\n  …and %d smaller items (%s). 'a' includes them." % (len(items) - limit, fmt(sum(x["size"] for x in items[limit:])))))

def parse_sel(s, n):
    out = set()
    for part in re.split(r"[,\s]+", s.strip()):
        if not part: continue
        m = re.match(r"^(\d+)(?:-(\d+))?$", part)
        if not m: return None
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if a < 1 or b > n or a > b: return None
        out.update(range(a, b + 1))
    return out

def ask(prompt):
    try:
        return input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        print(); sys.exit(0)

def review(title, items):
    """Show a group and ask what to clean. Returns False if the user quit."""
    if not items:
        print("\n" + bold(title) + ": nothing to clean.")
        return True
    if not any(i["group"] != items[0]["group"] for i in items):
        items.sort(key=lambda i: -i["size"])
    print("\n" + bold("== %s · %s ==" % (title, fmt(sum(i["size"] for i in items)))))
    show(items)
    rec = [i for i in items if i["rec"]]
    while True:
        opts = []
        if rec: opts.append("Enter = the %s marked %s (%s)" % (len(rec), green("*"), fmt(sum(i["size"] for i in rec))))
        opts += ["a = all", "numbers like 1,3-5", "s = skip", "q = quit"]
        ans = ask("\n  " + " · ".join(opts) + "\n  > ").lower()
        if ans == "q": return False
        if ans == "s" or (ans == "" and not rec): return True
        if ans == "": chosen = rec
        elif ans == "a": chosen = list(items)
        else:
            sel = parse_sel(ans, min(len(items), 60))
            if sel is None:
                print(red("  Didn't understand that.")); continue
            chosen = [items[n - 1] for n in sorted(sel)]
        if not chosen: return True
        nrm = [i for i in chosen if i["how"] in ("rm", "empty")]
        ntr = [i for i in chosen if i["how"] == "trash"]
        ncm = [i for i in chosen if i["how"] == "cmd"]
        print()
        if nrm: print("  " + yellow("Delete for good: ") + "%d items, %s" % (len(nrm), fmt(sum(i["size"] for i in nrm))))
        if ntr: print("  Move to Trash:   %d items, %s" % (len(ntr), fmt(sum(i["size"] for i in ntr))))
        for i in ncm: print("  Run:             " + " ".join(i["cmd"]))
        if ask("  Go ahead? [y/N] ").lower() in ("y", "yes"):
            clean(chosen)
            return True
        print("  Nothing changed.")

def fda_note():
    if DENIED:
        print(yellow("\nSome folders were off-limits, so totals may be low.") +
              " To include them, give your terminal app Full Disk Access:\n  System Settings > Privacy & Security > Full Disk Access, then run wipey again.")

def lens(path):
    path = os.path.abspath(os.path.expanduser(path))
    progress("Measuring " + tilde(path) + " (a home folder can take a minute or two)…")
    _, so, se = run(["du", "-k", "-x", "-d", "1", path], timeout=3600)
    done_progress()
    rows, total = [], 0
    for line in so.splitlines():
        k, _, p = line.partition("\t")
        if not k.strip().isdigit(): continue
        if os.path.abspath(p) == path: total = int(k) * 1024
        else: rows.append((int(k) * 1024, p))
    rows.sort(reverse=True)
    print(bold("%s · %s" % (tilde(path), fmt(total or sum(r[0] for r in rows)))))
    top = rows[0][0] if rows else 1
    for b, p in rows[:30]:
        bar = "█" * max(1, round(b / top * 24))
        print("  %9s  %-24s %s" % (fmt(b), green(bar) + " " * (24 - len(bar)), os.path.basename(p) + "/"))
    if len(rows) > 30: print(dim("  …and %d smaller folders" % (len(rows) - 30)))
    if "not permitted" in se:
        global DENIED
        DENIED = True
    fda_note()
    print(dim("\nLook inside one with: wipey lens <path>   (folders only; loose files count toward the total)"))

def main():
    global DRY
    args = sys.argv[1:]
    if sys.platform != "darwin" and not os.environ.get("WIPEY_TEST"):
        sys.exit("wipey only works on macOS. It won't run on Windows or Linux.")
    if "--dry-run" in args:
        DRY = True; args.remove("--dry-run")
    min_mb = 500
    if "--min" in args:
        k = args.index("--min")
        try:
            min_mb = int(args[k + 1]); del args[k:k + 2]
        except (IndexError, ValueError):
            sys.exit("--min needs a number of MB, like --min 250")
    cmd = args[0] if args else "all"
    if cmd in ("-h", "--help", "help"):
        print(__doc__); return
    if DRY: print(yellow("Dry run: nothing will be changed."))
    if cmd == "status":
        status(); return
    if cmd == "lens":
        lens(args[1] if len(args) > 1 else HOME); return
    single = {k: (t, f) for k, t, f in GROUPS}
    single["large"] = ("Large files", lambda: scan_large(min_mb))
    single["dupes"] = ("Duplicates", scan_dupes)
    if cmd in single:
        title, fn = single[cmd]
        items = fn(); done_progress()
        review(title, items)
        fda_note(); print(); status(); return
    if cmd not in ("all", "scan"):
        print(__doc__); sys.exit(1)
    print(bold("wipey") + "  "); status()
    found = []
    for key, title, fn in GROUPS:
        items = fn(); done_progress()
        found.append((key, title, items))
        print("  %-24s %9s   %s" % (title, fmt(sum(i["size"] for i in items)), dim("%d items" % len(items))))
    tot = sum(i["size"] for _, _, its in found for i in its)
    print("  %-24s %9s" % (bold("Total found"), bold(fmt(tot))))
    fda_note()
    if cmd == "scan":
        print(dim("\nReport only. Run wipey to clean, or wipey large / wipey dupes / wipey lens for more.")); return
    print(dim("\nNext: each group in turn. Nothing is removed until you say y."))
    for key, title, items in found:
        if key == "trash": continue
        if items and not review(title, items): break
    else:
        t = scan_trash(); done_progress()
        if t: review("Trash", t)
    print(); status()
    print(dim("More: wipey large · wipey dupes · wipey lens"))

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print()
