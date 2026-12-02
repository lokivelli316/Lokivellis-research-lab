#!/usr/bin/env python3
from __future__ import annotations
import hashlib,json,pathlib,re,subprocess,sys,zipfile

ROOT=pathlib.Path(__file__).resolve().parents[1]
DIST=ROOT/"dist"
DIST.mkdir(exist_ok=True)
NAME="Lokivelli_Research_Forge_PUBLIC_0.2.0_20261114"
ZIP=DIST/f"{NAME}.zip"
MANIFEST=DIST/f"{NAME}.SHA256_MANIFEST.json"

# The release is exactly what git tracks: never .env, runtime/, local keys or
# anything else that only exists on this machine.
tracked=subprocess.run(["git","-C",str(ROOT),"ls-files","-z"],capture_output=True,check=True).stdout.decode().split("\0")
SECRET_NAME=re.compile(r"(^|/)(\.env(\..*)?|.*\.(key|pem|token))$")
SECRET_VALUE=re.compile(rb"(sk-[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AIza[0-9A-Za-z_-]{20,}|nvapi-[A-Za-z0-9_-]{20,}|xai-[A-Za-z0-9]{20,}|gsk_[A-Za-z0-9]{20,})")
files=[];problems=[]
for rel in sorted(x for x in tracked if x):
    p=ROOT/rel
    if not p.is_file() or rel.startswith("dist/"):
        continue
    if SECRET_NAME.search(rel) and rel!=".env.example":
        problems.append(f"{rel}: secret-like file name"); continue
    data=p.read_bytes()
    if SECRET_VALUE.search(data):
        problems.append(f"{rel}: contains a key-shaped value")
    files.append({
        "path":rel,
        "bytes":len(data),
        "sha256":hashlib.sha256(data).hexdigest(),
    })

if problems:
    print("PUBLIC RELEASE PACKAGE FAIL: refusing to package")
    for x in problems: print("  -",x)
    sys.exit(1)

MANIFEST.write_text(json.dumps({
    "schema":"lokivelli.research_forge.public_release_manifest.v1",
    "release":NAME,
    "keyless_public_build":True,
    "file_count":len(files),
    "files":files,
},indent=2)+"\n",encoding="utf-8")

with zipfile.ZipFile(ZIP,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=9) as z:
    for item in files:
        z.write(ROOT/item["path"],f"{NAME}/{item['path']}")
    z.write(MANIFEST,f"{NAME}/SHA256_MANIFEST.json")

zip_hash=hashlib.sha256(ZIP.read_bytes()).hexdigest()
(DIST/f"{NAME}.zip.sha256").write_text(f"{zip_hash}  {ZIP.name}\n",encoding="utf-8")
print(f"PUBLIC RELEASE PACKAGE PASS: {ZIP}")
print(f"files={len(files)} sha256={zip_hash}")
