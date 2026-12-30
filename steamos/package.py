"""Builds the Decky plugin zip: out/cf-voice.zip (top folder cf-voice/).

    python package.py <runtime folder>

<runtime folder> = /out from build/Dockerfile (runtime/, python/, lib/, licenses/).
Needs dist/index.js (npm run build) first.
"""
import os
import stat
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)  # the Windows app's folder: shared modules
SHARED = ["cf_moonwow.py", "cf_voice.py", "cf_text.py", "cf_commands.py", "cf_phone.py", "cf_web.py", "cf_webpage.py", "cf_backbuttons_core.py", "wow_vocab.py", "wow_english.py"]
NAME = "cf-voice"


def sync_version():
    """The plugin's version = the Windows app's (cf_backbuttons_core.VERSION): both update together."""
    import json
    import re
    src = open(os.path.join(APP, "cf_backbuttons_core.py"), encoding="utf-8").read()
    ver = re.search(r'^VERSION = "([^"]+)"', src, re.M).group(1)
    path = os.path.join(HERE, "package.json")
    data = json.load(open(path, encoding="utf-8"))
    full = ver if ver.count(".") >= 2 else ver + ".0"
    if data.get("version") != full:
        data["version"] = full
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
    return ver


def main(runtime):
    ver = sync_version()
    print("CF Voice", ver)
    dist = os.path.join(HERE, "dist", "index.js")
    if not os.path.exists(dist):
        sys.exit("build the panel first: npm run build")
    os.makedirs(os.path.join(HERE, "out"), exist_ok=True)
    zpath = os.path.join(HERE, "out", NAME + ".zip")
    files = 0
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        def add(src, arc, exe=False):
            nonlocal files
            info = zipfile.ZipInfo.from_file(src, NAME + "/" + arc)
            mode = 0o755 if exe or os.access(src, os.X_OK) and not src.endswith((".py", ".json", ".js", ".txt", ".md")) else 0o644
            info.external_attr = (stat.S_IFREG | mode) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            with open(src, "rb") as f:
                z.writestr(info, f.read())
            files += 1

        for f in ("plugin.json", "main.py", "package.json"):
            add(os.path.join(HERE, f), f)
        add(dist, "dist/index.js")
        add(os.path.join(APP, "LICENSE"), "LICENSE")
        add(os.path.join(HERE, "README.md"), "README.md")
        for f in os.listdir(os.path.join(HERE, "backend")):
            if f.endswith(".py"):
                add(os.path.join(HERE, "backend", f), "bin/" + f)
        for f in SHARED:
            add(os.path.join(APP, f), "bin/" + f)
        for root, dirs, names in os.walk(runtime):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for n in names:
                src = os.path.join(root, n)
                if os.path.islink(src):
                    src = os.path.realpath(src)
                rel = os.path.relpath(os.path.join(root, n), runtime).replace(os.sep, "/")
                exe = rel in ("runtime/bin/python3.11",) or rel.endswith(".so") or ".so." in rel
                add(src, "bin/" + rel, exe)
    print("%s: %d files, %.1f MB" % (zpath, files, os.path.getsize(zpath) / 1e6))


if __name__ == "__main__":
    main(sys.argv[1])
