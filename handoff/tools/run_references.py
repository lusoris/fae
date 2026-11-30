#!/usr/bin/env python3
"""Run only the five delivered synthetic experiments in disposable copies."""
import json,shutil,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
rows=[]
for phase in range(43,48):
    source=ROOT/'evidence'/'recent'/f'FAE-v0.{phase}-delta'
    expected=json.loads((source/'results.json').read_text())
    with tempfile.TemporaryDirectory(prefix='fae-reference-') as temp:
        dst=Path(temp)/'phase';shutil.copytree(source,dst)
        # Prevent an old result file from masking a failed experiment.
        (dst/'results.json').unlink()
        run=subprocess.run([sys.executable,str(dst/'experiments.py')],cwd=dst,capture_output=True,text=True,timeout=120)
        try:
            actual=json.loads((dst/'results.json').read_text() if (dst/'results.json').exists() else run.stdout)
        except (ValueError,OSError):actual=None
        match=actual==expected and run.returncode==0
        row={'phase':phase,'exit':run.returncode,'exact_json_match':match,'scope':'synthetic reference only'}
        if not match:row['stderr']=run.stderr[-3000:];row['stdout_tail']=run.stdout[-1500:]
        rows.append(row)
print(json.dumps({'references':rows,'passed':sum(r['exact_json_match'] for r in rows),'total':len(rows)},indent=2))
raise SystemExit(0 if all(r['exact_json_match'] for r in rows) else 1)
