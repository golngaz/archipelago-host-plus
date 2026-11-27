"""Reconstruit hostplus.apworld à partir de src/hostplus (python build_apworld.py)."""
import os
import zipfile

here = os.path.dirname(os.path.abspath(__file__))
src = os.path.join(here, "src", "hostplus")
out = os.path.join(here, "hostplus.apworld")
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for f in files:
            if not f.endswith(".pyc"):
                p = os.path.join(root, f)
                z.write(p, os.path.join("hostplus", os.path.relpath(p, src)))
print("OK ->", out)
