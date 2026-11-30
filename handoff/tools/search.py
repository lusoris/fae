#!/usr/bin/env python3
"""Search evidence by FTS query or exact identifier; prints original file and lines."""
import argparse,sqlite3
from pathlib import Path
from build_index import DB,ROOT,main as build
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('mode',choices=['query','id','files','rebuild']);p.add_argument('term',nargs='?',default='');p.add_argument('--limit',type=int,default=20)
a=p.parse_args();limit=max(1,min(a.limit,200))
if a.mode=='rebuild' or not DB.exists():build()
if a.mode=='rebuild':raise SystemExit(0)
with sqlite3.connect(DB) as db:
    if a.mode=='query':
        try:
            rows=db.execute("SELECT path,line_start,line_end,snippet(passages,3,'[',']',' … ',32) FROM passages WHERE passages MATCH ? ORDER BY bm25(passages),path,line_start LIMIT ?",(a.term,limit)).fetchall()
        except sqlite3.OperationalError as e:p.error(f'invalid FTS5 query: {e}')
        for path,start,end,snip in rows:print(f'{path}:{start}-{end}\n  {snip}\n')
    elif a.mode=='id':
        rows=db.execute('SELECT path,line FROM identifiers WHERE id=? ORDER BY CASE WHEN path LIKE \'registries/%\' THEN 0 ELSE 1 END,path,line LIMIT ?',(a.term,limit)).fetchall()
        for path,line in rows:
            text=(ROOT/path).read_text(encoding='utf-8').splitlines()[line-1]
            print(f'{path}:{line}\n  {text[:700]}\n')
    else:
        rows=db.execute('SELECT path,bytes FROM files WHERE path LIKE ? ORDER BY path LIMIT ?',('%'+a.term+'%',limit)).fetchall()
        for path,size in rows:print(f'{size:>9}  {path}')
    if not rows:print('No matches in the recoverable indexed corpus; this is not proof of absence.')
