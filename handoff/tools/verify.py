#!/usr/bin/env python3
"""Verify immutable delivered files against the SHA-256 manifest."""
import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
m=json.loads((ROOT/'MANIFEST.json').read_text())
errors=[]
for row in m['files']:
    p=ROOT/row['path']
    if not p.is_file():errors.append([row['path'],'missing']);continue
    if p.stat().st_size!=row['bytes'] or hashlib.sha256(p.read_bytes()).hexdigest()!=row['sha256']:errors.append([row['path'],'changed'])
print(json.dumps({'checked':len(m['files']),'errors':errors,'derived_index_and_imports_excluded':True},indent=2))
raise SystemExit(bool(errors))
