"""Phase XLIII synthetic references. No biological, real machinery or FS25 validation."""
import json, itertools, math

# Reference lumped heat model: air/enclosure effective thermal mass and product mass.
# Arbitrary synthetic inputs; not commodity-specific parameters or design guidance.
def thermal(dt, outage=False):
    C_air=1200.0 # kJ/K (effective enclosure + air)
    C_product=8000.0*3.7 # kJ/K
    UA=0.45 # kW/K envelope
    K=0.8 # kW/K product-air coupling
    Qmax=22.0 # thermal kW
    COP=2.5 # constant synthetic approximation
    ambient=28.0
    air=5.0; product=22.0
    energy_boundary=energy_removed=energy_electric=energy_rejected=exposure=0.0
    initial=C_air*air+C_product*product
    points={0:{'air_C':air,'product_C':product}}
    # Continuous proportional controller with capacity limits, no actual control outputs.
    for n in range(round(24*3600/dt)):
        t=n*dt/3600
        load=UA*(ambient-air)+(3.0 if 5<=t<5.5 else 0.0)+0.4
        coupling=K*(product-air)
        q=max(0.0,min(Qmax,4.0*(air-3.0)))
        if outage and 10<=t<12: q=0.0
        air += dt*(load+coupling-q)/C_air
        product -= dt*coupling/C_product
        energy_boundary += dt*load
        energy_removed += dt*q
        energy_electric += dt*q/COP
        energy_rejected += dt*(q+q/COP)
        # Arbitrary descriptive degree-hours over 10 C: NOT a safety limit.
        exposure += max(0.0,product-10)*dt/3600
        if (n+1)*dt%(3600*2)==0:
            points[int((n+1)*dt/3600)]={'air_C':round(air,6),'product_C':round(product,6)}
    return {'step_s':dt,'outage':outage,'final_air_C':round(air,6),'final_product_C':round(product,6),'electric_kWh':round(energy_electric/3600,6),'removed_kWh_thermal':round(energy_removed/3600,6),'rejected_kWh_thermal':round(energy_rejected/3600,6),'product_degree_hours_above_arbitrary_10C':round(exposure,6),'balance_residual_kJ':round(C_air*air+C_product*product-initial-energy_boundary+energy_removed,9),'samples':points}

# Immutable genealogy and dispatch receipts. Conservative reachability, not quantitative contamination.
# Two inputs are mixed; one unrelated lot is shipped. Deduplicate receipt IDs.
def genealogy():
    transforms=[('e1',('A',),('A1','A2')),('e2',('A1','B'),('M1',)),('e3',('M1',),('P1','P2')),('e3',('M1',),('P1','P2'))]
    shipments=[('s1','P1','retailer1'),('s2','P2','retailer2'),('s3','C','retailer3'),('s1','P1','retailer1')]
    edges={}; seen={}
    def admit(receipt):
        if receipt[0] in seen:
            if seen[receipt[0]]!=receipt: raise ValueError('receipt ID conflict')
            return False
        seen[receipt[0]]=receipt; return True
    for e in transforms:
        if admit(e):
            for a in e[1]: edges.setdefault(a,set()).update(e[2])
    shipped=[s for s in shipments if admit(s)]
    def reach(lot):
        found={lot}; todo=[lot]
        while todo:
            for c in edges.get(todo.pop(),()):
                if c not in found: found.add(c); todo.append(c)
        return sorted(found)
    a=reach('A'); b=reach('B')
    conflict_rejected=False
    try: admit(('e3',('C',),('P1','P2')))
    except ValueError: conflict_rejected=True
    return {'A_affected_lots':a,'B_affected_lots':b,'A_affected_shipments':sorted(s[0] for s in shipped if s[1] in a),'B_affected_shipments':sorted(s[0] for s in shipped if s[1] in b),'unique_receipts':len(seen),'conflicting_duplicate_rejected':conflict_rejected}

# All jobs available at t=0. Static small exact oracle, not a reproduction of dynamic service paper.
# Travel time in synthetic minutes on a 1-D network. No part replenishment or uncertain travel.
workers=[{'name':'w1','start':0,'skills':{'hydraulic','electric'},'shift':100},{'name':'w2','start':10,'skills':{'hydraulic'},'shift':100}]
jobs=[{'id':'J1','pos':1,'skill':'hydraulic','duration':30,'weight':1},{'id':'J2','pos':2,'skill':'electric','duration':15,'weight':9},{'id':'J3','pos':9,'skill':'hydraulic','duration':10,'weight':4},{'id':'J4','pos':7,'skill':'hydraulic','duration':10,'weight':2}]
J={j['id']:j for j in jobs}
def score(routes):
    flat=[j for r in routes for j in r]
    if sorted(flat)!=sorted(J): return None
    total=0; times={}; travel=0
    for w,r in zip(workers,routes):
        pos=w['start']; clock=0
        for jid in r:
            j=J[jid]
            if j['skill'] not in w['skills']: return None
            d=abs(pos-j['pos'])*2; travel+=d; clock+=d+j['duration']; pos=j['pos']
            times[jid]=clock; total+=clock*j['weight']
        if clock>w['shift']: return None
    return {'routes':[list(r) for r in routes],'weighted_completion_min':total,'travel_min':travel,'completion_min':times}
def dispatch():
    feasible=[]
    for p in itertools.permutations(J):
        for cut in range(len(p)+1):
            s=score([p[:cut],p[cut:]])
            if s: feasible.append(s)
    exact=min(feasible,key=lambda s:(s['weighted_completion_min'],s['travel_min'],s['routes']))
    # FCFS arrival order from input, assign eligible worker with earliest projected finish.
    routes=[[],[]]; clocks=[0,0]; pos=[w['start'] for w in workers]
    for j in jobs:
        options=[(clocks[i]+abs(pos[i]-j['pos'])*2+j['duration'],i) for i,w in enumerate(workers) if j['skill'] in w['skills']]
        end,i=min(options); routes[i].append(j['id']); clocks[i]=end; pos[i]=j['pos']
    return {'feasible_enumerated':len(feasible),'exact':exact,'fcfs_earliest_finish':score(routes),'skill_violation_rejected':score([['J1','J3'],['J2','J4']]) is None}

def main():
    normal=thermal(30); fine=thermal(15); outage=thermal(30,True)
    g=genealogy(); d=dispatch()
    checks={
        'normal_energy_closure':abs(normal['balance_residual_kJ'])<1e-4,
        'outage_energy_closure':abs(outage['balance_residual_kJ'])<1e-4,
        'refined_energy_closure':abs(fine['balance_residual_kJ'])<1e-4,
        'condenser_balance':abs(normal['rejected_kWh_thermal']-normal['removed_kWh_thermal']-normal['electric_kWh'])<2e-6,
        'timestep_convergence_product':abs(normal['final_product_C']-fine['final_product_C'])<0.02,
        'timestep_convergence_energy':abs(normal['electric_kWh']-fine['electric_kWh'])<0.1,
        'product_air_distinction':normal['samples'][2]['product_C']>normal['samples'][2]['air_C']+2,
        'outage_increases_exposure':outage['product_degree_hours_above_arbitrary_10C']>normal['product_degree_hours_above_arbitrary_10C'],
        'recall_split_mix_and_downstream':g['A_affected_lots']==['A','A1','A2','M1','P1','P2'],
        'co_mixed_lot_ancestry':g['B_affected_lots']==['B','M1','P1','P2'],
        'unrelated_shipments_excluded':g['A_affected_shipments']==['s1','s2'],
        'receipt_dedup':g['unique_receipts']==6,
        'conflict_rejected':g['conflicting_duplicate_rejected'],
        'dispatch_feasible_oracle':d['exact']['weighted_completion_min']<=d['fcfs_earliest_finish']['weighted_completion_min'],
        'dispatch_skill_rejection':d['skill_violation_rejected'],
    }
    out={'evidence':'synthetic reference only; no safety or FS25 capability evidence','thermal':{'normal':normal,'refined':fine,'outage':outage},'genealogy':g,'dispatch':d,'checks':checks,'passed':sum(checks.values()),'total':len(checks)}
    print(json.dumps(out,sort_keys=True,indent=2))
    assert all(checks.values()),[k for k,v in checks.items() if not v]
if __name__=='__main__': main()
