#!/usr/bin/env python3
"""Phase XLIV synthetic references; no game or real-world validation."""
import json
from itertools import product
from fractions import Fraction

checks=[]
def check(name, value):
    assert value, name
    checks.append(name)

def resilience():
    # 10 units of demand; A/B share a corridor; C has independent access.
    # Reserve C capacity before disruption; no additional unreserved recourse.
    scenarios=[('normal',7,6,6,10),('shared_corridor',1,0,0,10),('A_only',1,0,6,10),('B_only',1,6,0,10)]
    def evaluate(a,b,r,scenario_set=scenarios):
        outcomes=[]
        for name,weight,ca,cb,cc in scenario_set:
            x,y=min(a,ca),min(b,cb)
            z=min(r,cc,10-x-y)
            shortage=10-x-y-z
            cost=2*x+3*y+6*z+Fraction(3,2)*r
            outcomes.append(dict(scenario=name,weight=weight,delivered=x+y+z,shortage=shortage,cost=float(cost),reserve_used=z))
        mean_shortage=sum(o['weight']*o['shortage'] for o in outcomes)/10
        mean_cost=sum(o['weight']*o['cost'] for o in outcomes)/10
        return dict(primary_A=a,primary_B=b,reserved_C=r,outcomes=outcomes,expected_shortage=mean_shortage,expected_cost=mean_cost,worst_shortage=max(o['shortage'] for o in outcomes))
    plans=[evaluate(a,10-a,r) for a in range(4,7) for r in range(11)]
    cheap=min(plans,key=lambda p:(p['outcomes'][0]['cost'],p['primary_A']*-1))
    economic=min(plans,key=lambda p:(p['expected_cost']+15*p['expected_shortage'],p['expected_cost'],p['reserved_C']))
    robust=min(plans,key=lambda p:(p['worst_shortage'],p['expected_cost'],p['reserved_C']))
    check('reserve plans enumerated',len(plans)==33)
    check('all plans conserve demand',all(o['delivered']+o['shortage']==10 for p in plans for o in p['outcomes']))
    check('shared corridor defeats nominal diversification',cheap['outcomes'][1]['delivered']==0)
    check('independent reserve covers enumerated scenarios',robust['worst_shortage']==0 and robust['reserved_C']==10)
    check('resilience has normal-period cost',robust['outcomes'][0]['cost']>cheap['outcomes'][0]['cost'])
    stress=evaluate(robust['primary_A'],robust['primary_B'],robust['reserved_C'],[('all_corridors',10,0,0,0)])
    check('no scenario guarantee beyond assumed availability',stress['worst_shortage']==10)
    return dict(plans=len(plans),scenarios=scenarios,normal_cost_policy=cheap,expected_penalty_policy=economic,worst_shortage_policy=robust,out_of_set_stress=stress,notes='Synthetic cost units; 15 per unit shortage penalty; scenario weights chosen, not estimated; no vehicle routing or dynamic reallocation of A/B.')

def packaging(pool, delay, wash_capacity, horizon=14, lost_at=None):
    # Each dispatch is one crate/day of capacity; returns after delay days,
    # a returned crate is dirty and washes before dispatch. No real hygiene claim.
    ready=set(range(pool)); dirty=set(); away={}; lost=set(); days=[]
    for day in range(horizon):
        for ident,due in list(away.items()):
            if due<=day:
                del away[ident]
                if lost_at==(day,ident): lost.add(ident)
                else: dirty.add(ident)
        washed=sorted(dirty)[:wash_capacity]
        dirty.difference_update(washed); ready.update(washed)
        dispatched=sorted(ready)[:6]
        ready.difference_update(dispatched)
        for ident in dispatched: away[ident]=day+delay
        states=[ready,dirty,set(away),lost]
        assert len(set.union(*states))==sum(map(len,states))==pool
        assert not (set(dispatched)&dirty)
        days.append(dict(day=day,dispatched=len(dispatched),shortage=6-len(dispatched),ready=len(ready),dirty=len(dirty),away=len(away),lost=len(lost),washed=len(washed)))
    return dict(pool=pool,return_delay_days=delay,wash_capacity_per_day=wash_capacity,total_dispatched=sum(d['dispatched'] for d in days),total_shortage=sum(d['shortage'] for d in days),daily=days)

def packaging_cases():
    cases={'baseline':packaging(18,3,6),'late_returns':packaging(18,4,6),'wash_bottleneck':packaging(18,3,3),'lost_asset':packaging(18,3,6,lost_at=(3,0)),'expanded_pool':packaging(24,4,6),'no_washing':packaging(18,3,0)}
    check('baseline meets all demand',cases['baseline']['total_shortage']==0)
    check('longer turn time causes shortage',cases['late_returns']['total_shortage']>0)
    check('pool expansion absorbs return delay',cases['expanded_pool']['total_shortage']==0)
    check('wash bottleneck causes shortage',cases['wash_bottleneck']['total_shortage']>0)
    check('asset loss retained in ledger',cases['lost_asset']['daily'][-1]['lost']==1 and cases['lost_asset']['total_shortage']>0)
    check('no clean crates fabricated when washing disabled',cases['no_washing']['total_dispatched']==18)
    check('all cases preserve physical crate counts',all(d['ready']+d['dirty']+d['away']+d['lost']==p['pool'] for p in cases.values() for d in p['daily']))
    return cases

def surplus():
    # Indivisible 1-unit lots for a tiny assignment oracle. Eligibility is fixture input,
    # not actual food/feed/safety assessment. One outlet per lot, including hold.
    lots={'L1':('retail','donation','feed','hold'),'L2':('retail','hold'),'L3':('donation','feed','hold'),'L4':('feed','digester','hold'),'L5':('digester','hold'),'L6':('hold',)}
    capacity={'retail':1,'donation':2,'feed':1,'digester':1,'hold':6}
    # Demonstrate greed can consume flexible slots and displace a restricted lot.
    preference={'retail':0,'donation':1,'feed':2,'digester':3,'hold':4}
    def counts(assign): return {k:assign.count(k) for k in capacity}
    def valid(assign): return all(v<=capacity[k] for k,v in counts(assign).items())
    def score(assign):
        c=counts(assign)
        return (c['retail']+c['donation'],c['feed'],c['digester'],-c['hold'])
    greedy=[]
    # Highest price first; within outlet, take earliest input ordering.
    # L1 could use donation, while L2 can only use retail; L3 donation only for human use.
    for lot,options in lots.items():
        greedy.append(next(o for o in sorted(options,key=preference.get) if greedy.count(o)<capacity[o]))
    # Reverse ordering variant demonstrates why unknown/hold is never relaxed.
    feasible=[a for a in product(*lots.values()) if valid(a)]
    # Lex objective: human consumption, feed, energy, then minimize retained hold;
    # tie-break lexicographically for reproducibility.
    optimum=max(feasible,key=lambda a:(score(a),a))
    check('outlet capacities respected',valid(optimum))
    check('ineligible lot stays held',optimum[-1]=='hold')
    check('each lot assigned once',len(optimum)==len(lots))
    check('exact reference dominates greedy lex objective',score(optimum)>score(greedy))
    check('known feasible human delivery target',score(optimum)[0]==3)
    def summarize(a): return dict(assignment=dict(zip(lots,a)),counts=counts(a),lex_score=score(a))
    return dict(eligibility=lots,capacity=capacity,feasible_assignments=len(feasible),greedy=summarize(greedy),exact=summarize(optimum),notes='Policy preference illustrative, not a universal waste hierarchy or actual approval to release food.')

def main():
    results={'resilience':resilience(),'packaging':packaging_cases(),'surplus':surplus()}
    results['checks']={'passed':len(checks),'names':checks}
    print(json.dumps(results,indent=2,sort_keys=True))
if __name__=='__main__': main()
