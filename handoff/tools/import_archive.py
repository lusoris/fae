#!/usr/bin/env python3
"""Preserve and index an authorized original archive; never execute its content."""
import argparse,hashlib,json,shutil,stat,zipfile,tempfile
from pathlib import Path,PurePosixPath
from build_index import ROOT,main as build
p=argparse.ArgumentParser(description=__doc__);p.add_argument('archive',type=Path);a=p.parse_args();src=a.archive.resolve()
if not src.is_file() or src.stat().st_size>512*1024*1024:p.error('expected a local ZIP <=512 MiB')
with src.open('rb') as f: digest=hashlib.file_digest(f,'sha256').hexdigest() if hasattr(hashlib,'file_digest') else hashlib.sha256(f.read()).hexdigest()
base=ROOT/'imports';base.mkdir(exist_ok=True);dest=base/digest
if dest.exists():print('Already imported:',dest);build();raise SystemExit(0)
with zipfile.ZipFile(src) as z:
    entries=z.infolist();seen=set();total=0
    if len(entries)>20000:p.error('too many archive entries')
    for item in entries:
        n=item.filename;parts=PurePosixPath(n).parts
        if not parts or n.startswith('/') or '\\' in n or any(x in ('.','..') or ':' in x for x in n.split('/')) or stat.S_ISLNK(item.external_attr>>16):p.error(f'unsafe path: {n}')
        key='/'.join(parts).casefold()
        if key in seen:p.error(f'duplicate path: {n}')
        seen.add(key);total+=item.file_size
        if item.file_size>128*1024*1024 or total>1024*1024*1024:p.error('uncompressed size limit exceeded')
    with tempfile.TemporaryDirectory(dir=base) as td:
        stage=Path(td)/'stage';stage.mkdir();out=stage/'extracted';out.mkdir()
        for item in entries:
            target=out.joinpath(*PurePosixPath(item.filename).parts)
            if item.is_dir():target.mkdir(parents=True,exist_ok=True);continue
            target.parent.mkdir(parents=True,exist_ok=True)
            with z.open(item) as source,target.open('xb') as f:shutil.copyfileobj(source,f)
        shutil.copyfile(src,stage/'original.zip')
        (stage/'receipt.json').write_text(json.dumps({'archive_name':src.name,'sha256':digest,'entries':len(entries),'uncompressed_bytes':total,'status':'imported, not reconciled or executed'},indent=2)+'\n')
        stage.rename(dest)
print('Imported:',dest);build()
