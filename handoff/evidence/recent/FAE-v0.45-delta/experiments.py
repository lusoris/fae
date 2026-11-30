"""FAE XLV: dependency-free synthetic reference fixtures; no game or treatment authority."""
from fractions import Fraction as F
from itertools import product
from pathlib import Path
import json

checks=[]
def check(name, condition):
    assert condition, name
    checks.append(name)

def split(feed, fractions):
    if set(feed)!=set(fractions) or any(v<0 for v in feed.values()) or any(not 0<=v<=1 for v in fractions.values()):
        raise ValueError('incomplete or invalid partition')
    first={k:v*fractions[k] for k,v in feed.items()}
    return first,{k:feed[k]-v for k,v in first.items()}

def component_fixture():
    # Disjoint components; dry other excludes named elements; kg, fictional composition.
    feed=dict(water=F(900),N=F(5),P=F(3),Zn=F(1,10),other_dry=F(919,10))
    solid,liquid=split(feed,dict(water=F(1,10),N=F(1,5),P=F(7,10),Zn=F(3,4),other_dry=F(11,20)))
    concentrate,residual=split(liquid,dict(water=F(1,5),N=F(4,5),P=F(4,5),Zn=F(4,5),other_dry=F(3,5)))
    outs=[solid,concentrate,residual]
    check('component feed mass is 1000 kg',sum(feed.values())==1000)
    check('every component closes exactly',all(sum(o[k] for o in outs)==v for k,v in feed.items()))
    check('wet mass closes',sum(sum(o.values()) for o in outs)==sum(feed.values()))
    check('no negative outputs',all(v>=0 for o in outs for v in o.values()))
    check('concentration may increase zinc wet-mass fraction',concentrate['Zn']/sum(concentrate.values())>liquid['Zn']/sum(liquid.values()))
    check('residual retains nonzero nitrogen phosphorus and zinc',all(residual[k]>0 for k in ('N','P','Zn')))
    try: split(feed,{k:F(2) for k in feed}); raise AssertionError('invalid fraction accepted')
    except ValueError: checks.append('invalid split fraction rejected')
    try: split(feed,{'water':F(1,2)}); raise AssertionError('missing components accepted')
    except ValueError: checks.append('unknown partition not zero-filled')
    def summary(v):
        mass=sum(v.values());return {'wet_kg':float(mass),'components_kg':{k:float(x) for k,x in v.items()},'N_kg_per_t_wet':float(v['N']*1000/mass),'Zn_g_per_kg_wet':float(v['Zn']*1000/mass),'release':'unclassified'}
    return {k:summary(v) for k,v in zip(('input','solid','liquid_intermediate','concentrate','residual'),(feed,solid,liquid,concentrate,residual))}

def nutrient_fixture():
    # A near field cannot receive more P than its cap. B is distant and P-hungry.
    # Synthetic indivisible eligible lots (N,P,wet mass) and distance units; no real application advice.
    lots=[('P-rich-1',2,4,10,(1,5)),('P-rich-2',2,4,10,(1,5)),('N-rich-1',4,1,6,(2,4)),('N-rich-2',4,1,6,(2,4)),('N-rich-3',4,1,6,(2,4)),('unknown',4,1,6,(1,1))]
    targets=((8,4),(8,8)); caps=targets
    def evaluate(a):
        delivered=[[0,0],[0,0]];cost=0
        for i,d in enumerate(a):
            name,n,p,m,dist=lots[i]
            if d==-1: continue
            if name=='unknown': return None
            delivered[d][0]+=n;delivered[d][1]+=p;cost+=m*dist[d]
            if any(delivered[d][j]>caps[d][j] for j in (0,1)): return None
        deficits=[[targets[d][j]-delivered[d][j] for j in (0,1)] for d in (0,1)]
        return {'assignment':{l[0]:('held' if d==-1 else 'AB'[d]) for l,d in zip(lots,a)},'delivered':delivered,'unmet':sum(map(sum,deficits)),'deficits':deficits,'wet_mass_distance':cost}
    a=[-1]*len(lots)
    for i,l in enumerate(lots):
        for d in sorted((0,1),key=lambda d:l[-1][d]):
            trial=a[:];trial[i]=d
            if evaluate(trial) is not None: a=trial;break
    baseline=evaluate(a)
    feasible=[v for a in product((-1,0,1),repeat=len(lots)) if (v:=evaluate(a)) is not None]
    best=min(feasible,key=lambda v:(v['unmet'],v['wet_mass_distance'],tuple(v['assignment'].values())))
    check('nutrient exact oracle enumerates all 729 assignments',3**len(lots)==729)
    check('nutrient optimal improves greedy shortage',best['unmet']<baseline['unmet'])
    check('unknown excluded from every feasible plan',all(v['assignment']['unknown']=='held' for v in feasible))
    check('all allocations respect both independent caps',all(all(v['delivered'][d][j]<=caps[d][j] for d in (0,1) for j in (0,1)) for v in feasible))
    check('exact fills more demand than cheapest plan',best['unmet']<min(feasible,key=lambda v:v['wet_mass_distance'])['unmet'])
    check('nutrient deficits explicitly reported',best['unmet']==sum(map(sum,best['deficits'])))
    return {'lots':lots,'target_N_P':targets,'feasible_assignments':len(feasible),'greedy':baseline,'exact':best,'objective':'lexicographic equal-weight synthetic deficits then mass-distance; no real nutrient equivalence'}

def water_fixture():
    # Fictional eligibility labels A and B, not regulatory water classes.
    # Three periods; arrivals at beginning, then service, then capped segregated storage.
    arrivals=[(4,3,2),(0,3,1),(3,0,1)]
    demands=[(1,3),(4,2),(2,2)] # strict A-only and flexible A/B; unit volumes
    cap=(4,4)
    def options(stock,t):
        A,B=stock; strict,flex=demands[t]
        for s in range(min(A,strict)+1):
            for fa in range(min(A-s,flex)+1):
                for fb in range(min(B,flex-fa)+1):
                    yield s,fa,fb
    def transition(state,t,action):
        A,B=(state[j]+arrivals[t][j] for j in (0,1)); s,fa,fb=action
        if action not in options((A,B),t): raise ValueError('ineligible or excessive allocation')
        raw=(A-s-fa,B-fb); end=tuple(min(raw[j],cap[j]) for j in (0,1)); spill=tuple(raw[j]-end[j] for j in (0,1))
        held=arrivals[t][2]
        assert A+B+held==s+fa+fb+sum(end)+sum(spill)+held
        return end,{'period':t+1,'start':state,'arrivals':arrivals[t],'served_strict':s,'served_flexible_A':fa,'served_flexible_B':fb,'unmet_strict':demands[t][0]-s,'unmet_flexible':demands[t][1]-fa-fb,'end':end,'unallocated_excess':spill,'unknown_held':held}
    def summarize(history):
        return {'unmet_strict':sum(r['unmet_strict'] for r in history),'unmet_flexible':sum(r['unmet_flexible'] for r in history),'unallocated_excess':sum(sum(r['unallocated_excess']) for r in history),'unknown_held':sum(r['unknown_held'] for r in history),'history':history}
    def obj(v): return (v['unmet_strict'],v['unmet_flexible'],v['unallocated_excess'])
    def enumerate_plans(state,t,history):
        if t==len(arrivals): yield summarize(history);return
        stock=tuple(state[j]+arrivals[t][j] for j in (0,1))
        for a in options(stock,t):
            end,row=transition(state,t,a);yield from enumerate_plans(end,t+1,history+[row])
    state=(0,0);history=[]
    for t in range(len(arrivals)):
        A,B=(state[j]+arrivals[t][j] for j in (0,1));s=min(A,demands[t][0]);fa=min(A-s,demands[t][1]);fb=min(B,demands[t][1]-fa)
        state,row=transition(state,t,(s,fa,fb));history.append(row)
    greedy=summarize(history); plans=list(enumerate_plans((0,0),0,[]));best=min(plans,key=obj)
    check('water horizon-aware plan improves strict shortage',best['unmet_strict']<greedy['unmet_strict'])
    check('unclassified water always segregated',all(p['unknown_held']==4 for p in plans))
    check('all plans conserve all volume including excess and held',all(sum(sum(a) for a in arrivals)==sum(r['served_strict']+r['served_flexible_A']+r['served_flexible_B']+sum(r['unallocated_excess'])+r['unknown_held'] for r in p['history'])+sum(p['history'][-1]['end']) for p in plans))
    check('segregated storage never exceeds capacity',all(all(0<=r['end'][j]<=cap[j] for j in (0,1)) for p in plans for r in p['history']))
    check('strict service only consumes grade A',all(r['served_strict']+r['served_flexible_A']<=r['start'][0]+r['arrivals'][0] for p in plans for r in p['history']))
    try: transition((0,0),0,(5,0,0));raise AssertionError('invalid action accepted')
    except ValueError: checks.append('over-capacity service rejected')
    return {'arrivals_A_B_unknown':arrivals,'demands_strict_flexible':demands,'storage_cap':cap,'feasible_plans':len(plans),'greedy':greedy,'exact':best,'objective':'lexicographic strict unmet, flexible unmet, excess; excess held for authorized disposition, not automatic discharge'}

if __name__=='__main__':
    results={'scope':'synthetic only; no runtime or physical validation','component_partition':component_fixture(),'nutrient_allocation':nutrient_fixture(),'water_allocation':water_fixture()}
    results['checks']={'passed':len(checks),'names':checks}
    p=Path(__file__).with_name('results.json');p.write_text(json.dumps(results,indent=2,sort_keys=True)+'\n')
    print(json.dumps({'checks':len(checks),'nutrient':results['nutrient_allocation'],'water':{k:v for k,v in results['water_allocation'].items() if k not in ('greedy','exact')},'water_greedy':{k:v for k,v in results['water_allocation']['greedy'].items() if k!='history'},'water_exact':{k:v for k,v in results['water_allocation']['exact'].items() if k!='history'},'components':results['component_partition']},indent=2))
