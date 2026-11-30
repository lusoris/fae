#!/usr/bin/env python3
"""Synthetic discrete water accounting and planning oracles. No real hydraulic design."""
from itertools import product
from pathlib import Path
import json

checks = []
def check(name, condition):
    assert condition, name
    checks.append(name)

def flood():
    a = [0,2,6,2,0,0,0]
    b = [0,0,0,6,2,0,0]
    baseline = [x+y for x,y in zip(a,b)]
    delay = [0]+a[:-1]
    delayed = [x+y for x,y in zip(delay,b)]
    # Storage at A only. Integer volumes per equal-duration interval; ideal releases,
    # no inflow forecast uncertainty, head relation, evaporation or inundation.
    cap = 4
    feasible = []
    def walk(t, stock, releases, stocks):
        if t == len(a):
            if stock == 0:
                outlet = [x+y for x,y in zip(releases,b)]
                feasible.append((max(outlet), sum(x*x for x in outlet), tuple(releases),tuple(stocks),outlet))
            return
        available = stock+a[t]
        for release in range(min(available, 6)+1):
            nxt = available-release
            if nxt <= cap:
                walk(t+1,nxt,releases+[release],stocks+[nxt])
    walk(0,0,[],[])
    best = min(feasible)
    check('flood: baseline conserves combined volume', sum(baseline)==sum(a)+sum(b))
    check('flood: delay conserves combined volume', sum(delayed)==sum(baseline))
    check('flood: blind delay worsens outlet peak', max(delayed)>max(baseline))
    check('flood: best plan reduces outlet peak', best[0]<max(baseline))
    check('flood: best plan closes storage', best[3][-1]==0 and sum(best[2])==sum(a))
    check('flood: capacity and step balance', all(0<=s<=cap and s==((best[3][i-1] if i else 0)+a[i]-best[2][i]) for i,s in enumerate(best[3])))
    check('flood: independent lower bound attained', best[0]==max(b))
    return dict(a=a,b=b,baseline=baseline,blind_delay=delayed,optimized=best[4],release=list(best[2]),storage=list(best[3]),feasible_plans=len(feasible),peaks=[max(baseline),max(delayed),best[0]],volume=sum(baseline),capacity=cap)

def accounting():
    # Withdrawals split into consumptive use, recoverable return, nonrecoverable export.
    # Same basin, same period, zero stock change; recoverability assigned, not measured.
    rows=[]
    for name,w,c,r,n in [('reference',100,60,40,0),('field_efficiency',75,60,15,0),('rebound',75,70,5,0),('nonrecoverable_loss',100,60,20,20)]:
        assert w==c+r+n
        rows.append(dict(name=name,withdrawal=w,consumption=c,recoverable_return=r,nonrecoverable_return=n,net_depletion=w-r))
    base,efficient,rebound,loss=rows
    check('accounting: all water balances close',all(x['withdrawal']==x['consumption']+x['recoverable_return']+x['nonrecoverable_return'] for x in rows))
    check('accounting: withdrawal reduction 25',base['withdrawal']-efficient['withdrawal']==25)
    check('accounting: no net savings',base['net_depletion']==efficient['net_depletion'])
    check('accounting: rebound increases depletion',rebound['net_depletion']>base['net_depletion'])
    check('accounting: nonrecoverable return is depletion',loss['net_depletion']==80)
    check('accounting: recoverable return not additional external input',base['withdrawal']-base['recoverable_return']==60)
    return rows

def drought():
    # Shared reservoir, four steps. Known inflows, hard release/terminal reserve,
    # two demand classes, return from low-priority withdrawal delayed one step.
    inflow=[3,0,0,2]; high=[1,3,3,1]; low=[4,2,2,3]; initial=7; terminal=2; minimum=1; capacity=10
    def replay(alloc):
        stock=initial; pending=0; rows=[]
        for t,(h,l) in enumerate(alloc):
            avail=stock+inflow[t]+pending
            spill=max(0,avail-capacity); avail-=spill
            if not(0<=h<=high[t] and 0<=l<=low[t] and h+l+minimum<=avail): return None
            nxt=avail-h-l-minimum
            ret=l//2
            rows.append(dict(stock=nxt,return_arrived=pending,return_pending=ret,spill=spill,high=h,low=l))
            stock,pending=nxt,ret
        return rows
    def score(rows):
        return (sum(high[i]-r['high'] for i,r in enumerate(rows)),sum(low[i]-r['low'] for i,r in enumerate(rows)), -rows[-1]['stock'])
    possibilities=[list(product(range(h+1),range(l+1))) for h,l in zip(high,low)]
    feasible=[]
    for plan in product(*possibilities):
        rows=replay(plan)
        if rows is not None and rows[-1]['stock']>=terminal:
            feasible.append((score(rows),plan,rows))
    best=min(feasible,key=lambda x:(x[0],x[1]))
    # A greedy rule that respects a static terminal-reserve floor and minimum release
    # each step but does not anticipate the next step's environmental release.
    # Give it a reserve for all remaining mandatory releases instead; use only known
    # current supply, not future return/inflow, so all cases remain feasible here.
    stock=initial; pending=0; greedy=[]
    for t in range(len(inflow)):
        available=min(capacity,stock+inflow[t]+pending)
        budget=max(0,available-terminal-minimum*(len(inflow)-t))
        h=min(high[t],budget); l=min(low[t],budget-h)
        greedy.append((h,l)); stock=available-minimum-h-l; pending=l//2
    gr=replay(greedy)
    check('drought: greedy feasible',gr is not None and gr[-1]['stock']>=terminal)
    check('drought: optimal meets terminal reserve',best[2][-1]['stock']>=terminal)
    check('drought: horizon improves priority objective',best[0]<score(gr))
    for label, rows in [('greedy',gr),('exact',best[2])]:
        # Low-priority use includes a recoverable component; final pending is not
        # available reservoir inventory. Environmental release exits boundary.
        lhs=initial+sum(inflow)
        rhs=rows[-1]['stock']+rows[-1]['return_pending']+sum(r['high']+r['low']-r['return_pending']+r['spill']+minimum for r in rows)
        check(f'drought: {label} whole-boundary balance',lhs==rhs)
        check(f'drought: {label} causal return and nonnegative stock',all(r['return_arrived']==(rows[i-1]['return_pending'] if i else 0) and 0<=r['stock']<=capacity for i,r in enumerate(rows)))
    check('drought: infeasible withdrawals rejected',replay([(99,0)]+greedy[1:]) is None)
    check('drought: hard terminal reserve filters schedules',all(r[-1]['stock']>=terminal for _,_,r in feasible))
    return dict(inflow=inflow,high_demand=high,low_demand=low,initial=initial,terminal_reserve=terminal,minimum_release=minimum,enumerated=__import__('math').prod(map(len,possibilities)),feasible_plans=len(feasible),greedy=dict(rows=gr,score=score(gr)),exact=dict(rows=best[2],score=best[0]))

if __name__=='__main__':
    out=dict(flood=flood(),water_accounting=accounting(),drought=drought(),checks=checks,checks_passed=len(checks),scope='Synthetic reference only; no hydraulic, biological, game or regulatory validation')
    Path(__file__).with_name('results.json').write_text(json.dumps(out,indent=2,sort_keys=True)+'\n')
    print(json.dumps(out,indent=2))
