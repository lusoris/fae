#!/usr/bin/env python3
"""Build a local, non-executing evidence index; preserves source and branch identity."""
import hashlib,json,re,sqlite3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
DB=ROOT/'registries'/'research.sqlite3'
ID=re.compile(r'(?<![\w-])(?:P\d{2}-[SCGF]\d{2,3}|[SMGPC]\d{2,4})(?![\w-])')
def main():
    tmp=DB.with_suffix('.tmp')
    tmp.unlink(missing_ok=True)
    with sqlite3.connect(tmp) as db:
        db.executescript('''CREATE TABLE files(path TEXT PRIMARY KEY,sha256 TEXT,bytes INTEGER,origin TEXT);CREATE VIRTUAL TABLE passages USING fts5(path UNINDEXED,line_start UNINDEXED,line_end UNINDEXED,text,tokenize='unicode61');CREATE TABLE identifiers(id TEXT,path TEXT,line INTEGER,PRIMARY KEY(id,path,line));CREATE INDEX identifiers_id ON identifiers(id);''')
        roots=[ROOT/'evidence',ROOT/'registries',ROOT/'controller']
        imported=ROOT/'imports'
        if imported.exists():roots.extend(p/'extracted' for p in sorted(imported.iterdir()) if (p/'extracted').is_dir())
        for base in roots:
            for p in sorted(base.rglob('*')):
                if not p.is_file() or p.suffix.lower() not in {'.md','.json','.txt','.py','.csv','.toml','.yaml','.yml','.lua','.rs'}:continue
                raw=p.read_bytes(); rel=p.relative_to(ROOT).as_posix()
                if len(raw)>20*1024*1024:continue
                try:lines=raw.decode('utf-8').splitlines()
                except UnicodeError:continue
                db.execute('INSERT INTO files VALUES (?,?,?,?)',(rel,hashlib.sha256(raw).hexdigest(),len(raw),base.relative_to(ROOT).as_posix()))
                for i,line in enumerate(lines,1):
                    for ident in set(ID.findall(line)):
                        db.execute('INSERT OR IGNORE INTO identifiers VALUES (?,?,?)',(ident,rel,i))
                # Fixed windows retain precise source lines; no generated summary replaces original text.
                for start in range(0,len(lines),32):
                    end=min(start+40,len(lines))
                    db.execute('INSERT INTO passages VALUES (?,?,?,?)',(rel,start+1,end,'\n'.join(lines[start:end])))
        counts={t:db.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in ('files','passages','identifiers')}
        assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    tmp.replace(DB)
    print(json.dumps(counts,indent=2))
if __name__=='__main__':main()
