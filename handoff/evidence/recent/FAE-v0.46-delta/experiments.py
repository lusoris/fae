#!/usr/bin/env python3
"""Synthetic contract references, not validated ecological predictions. Standard library only."""
from collections import deque
from fractions import Fraction as F
from itertools import combinations, product
from pathlib import Path
import json, math
checks = []
def check(name, condition):
    if not condition: raise AssertionError(name)
    checks.append(name)

def connected(cells, a, b, forbidden=frozenset()):
    if a not in cells or b not in cells or a in forbidden or b in forbidden: return False
    seen={a}; queue=deque([a])
    while queue:
        x,y=queue.popleft()
        for q in [(x+1,y),(x-1,y),(x,y+1),(x,y-1)]:
            if q in cells and q not in seen and q not in forbidden:
                seen.add(q);queue.append(q)
    return b in seen

def landscape():
    # 7x5 unit-area grid: two existing habitat cores, five bridge cells, five isolated high-quality cells.
    # No diagonals or jumps; binary model for demonstration only.
    cores={(0,2),(6,2)}
    bridge=[(i,2) for i in range(1,6)]
    other=[(0,0),(1,0),(3,0),(5,0),(6,0)]
    values={**dict.fromkeys(bridge,2),**dict.fromkeys(other,5)}
    def evaluate(choice):
        hab=cores|set(choice)
        a,b=sorted(cores)
        return {'cells':sorted(choice),'area_units':len(choice),'quality_sum':sum(values[c] for c in choice),
                'connected':connected(hab,a,b),
                'road_sensitive_connected_if_crossing_closed':connected(hab,a,b,{(3,2)})}
    plans=[evaluate(x) for x in combinations(sorted(values),5)]
    local=max(plans,key=lambda p:(p['quality_sum'],p['connected']))
    network=max(plans,key=lambda p:(p['connected'],p['quality_sum']))
    check('layout enumeration complete',len(plans)==math.comb(10,5)==252)
    check('equal intervention area',local['area_units']==network['area_units']==5)
    check('local habitat score does not imply core connectivity',not local['connected'] and network['connected'])
    check('crossing closure invalidates connected layout',not network['road_sensitive_connected_if_crossing_closed'])
    check('existing habitat remains protected',all(not (set(map(tuple,p['cells']))&cores) for p in plans))
    check('opportunity cost explicitly retained',local['quality_sum']>network['quality_sum'])
    # Two parallel series paths of equal length (each path has two unit resistors).
    # This hand-derived network is an analogy, not a biological resistance calibration.
    r_one=F(2);r_parallel=1/(1/F(2)+1/F(2))
    check('parallel electrical path reduces effective resistance',r_parallel==1 and r_one==2)
    return {'core_cells':sorted(cores),'candidate_cells': [{'cell':c,'quality':values[c]} for c in sorted(values)],'plans':len(plans),
            'connecting_plans':sum(p['connected'] for p in plans),'local_quality_first':local,'connectivity_first':network,
            'electrical_analogy':{'single_path_ohm':float(r_one),'parallel_paths_ohm':float(r_parallel)}}

def buffers():
    # Three independent flow paths. Incoming load and water are independent invented observations.
    # Each unit of treatment on a path intercepts at most 20 kg of sediment; 80% of contacted load is retained.
    # No water absorption or dissolved nutrient treatment assumed. Capacity is a contact limit, not design guidance.
    inflow=[30,60,10];water=[30,60,10];eff=F(4,5)
    def eval_plan(units):
        contact=[min(F(l),F(20*u)) for l,u in zip(inflow,units)]
        retained=[eff*c for c in contact]
        bypass=[F(l)-c for l,c in zip(inflow,contact)]
        treated_out=[c-r for c,r in zip(contact,retained)]
        assert all(F(l)==r+b+t for l,r,b,t in zip(inflow,retained,bypass,treated_out))
        return {'allocation':units,'sediment_retained_kg':float(sum(retained)),
                'sediment_exported_kg':float(sum(bypass)+sum(treated_out)),
                'sediment_bypass_kg':float(sum(bypass)), 'water_exported_m3':sum(water)}
    plans=[eval_plan(p) for p in product(range(4),repeat=3) if sum(p)==3]
    uniform=eval_plan((1,1,1)); exact=max(plans,key=lambda p:p['sediment_retained_kg'])
    none=eval_plan((0,0,0))
    check('buffer allocation enumeration complete',len(plans)==10)
    check('same budget',sum(uniform['allocation'])==sum(exact['allocation'])==3)
    check('all mass balances close',all(p['sediment_retained_kg']+p['sediment_exported_kg']==100 for p in plans))
    check('no intervention exports all sediment',none['sediment_exported_kg']==100)
    check('targeting outperforms uniform in fixture',exact['sediment_retained_kg']>uniform['sediment_retained_kg'])
    check('water is not removed by sediment interception',all(p['water_exported_m3']==100 for p in plans))
    check('contact bypass remains explicit',all(p['sediment_exported_kg']>=p['sediment_bypass_kg']>=0 for p in plans))
    return {'inflow_sediment_kg':inflow,'inflow_water_m3':water,'plans':len(plans),'no_intervention':none,'uniform':uniform,'targeted':exact,'all_plans':plans}

def alley():
    # Equal total land; 20 cells each of 1 m2, tree rows occupy 2 cells. One abstract period, litres = mm on 1m2.
    # Artificial light attenuation, evaporation protection, tree water demand; not a crop model.
    # Every withdrawal competes proportionally for local water. No hydraulic lift, interception, or lateral flow.
    N=20; initial=F(5); capacity=F(30)
    def evaluate(tree_positions, rain, tree_demand_enabled=True):
        cell_results=[]
        for i in range(N):
            tree=i in tree_positions
            d=min((abs(i-j) for j in tree_positions),default=N)
            # local light reduction near trees; an invented shelter effect on unproductive evaporation
            light=F(1)-max(F(0),F(4-d,10)) if not tree else F(0)
            evap=F(5)*(1-max(F(0),F(6-d,10)))
            crop_demand=F(12)*light
            root_demand=max(F(0),F(6-d,2)) if tree_demand_enabled else F(0)
            if not tree_positions: root_demand=F(0)
            available=initial+rain
            drainage=max(F(0),available-capacity); available-=drainage
            demand=evap+crop_demand+root_demand
            ratio=min(F(1),available/demand) if demand else F(1)
            e,c,t=(x*ratio for x in (evap,crop_demand,root_demand)); storage=available-e-c-t
            assert initial+rain==drainage+e+c+t+storage
            assert 0<=storage<=capacity and c>=0 and t>=0 and e>=0
            assert not tree or c==0
            cell_results.append({'cell':i,'tree':tree,'light_fraction':light,'crop':c,'tree_uptake':t,'evaporation':e,'drainage':drainage,'storage':storage})
        totals={k:sum(r[k] for r in cell_results) for k in ['crop','tree_uptake','evaporation','drainage','storage']}
        assert N*(initial+rain)==sum(totals.values())
        return {'tree_cells':list(tree_positions),'crop_area_m2':N-len(tree_positions),'rain_mm':float(rain),
                'crop_transpiration_proxy_l':float(totals['crop']),'crop_transpiration_per_crop_m2':float(totals['crop']/(N-len(tree_positions))),
                'tree_uptake_l':float(totals['tree_uptake']),'evaporation_l':float(totals['evaporation']),
                'drainage_l':float(totals['drainage']),'final_storage_l':float(totals['storage']),
                'exact_balance_residual_l':str(N*(initial+rain)-sum(totals.values())),
                'cells':[{k:float(v) if isinstance(v,F) else v for k,v in r.items()} for r in cell_results]}
    scenarios={}
    for name,rain in [('dry',F(3)),('wet',F(30))]:
        scenarios[name]={'open':evaluate((),rain),'tree_rows':evaluate((5,15),rain),'no_root_competition_counterfactual':evaluate((5,15),rain,False)}
    dry=scenarios['dry'];wet=scenarios['wet']
    check('all cell and domain water balances exact',all(p['exact_balance_residual_l']=='0' for s in scenarios.values() for p in s.values()))
    check('tree area debited once',dry['tree_rows']['crop_area_m2']==18 and dry['open']['crop_area_m2']==20)
    check('no tree uptake in open field',all(s['open']['tree_uptake_l']==0 for s in scenarios.values()))
    check('root demand competing for finite dry water reduces crop proxy',dry['no_root_competition_counterfactual']['crop_transpiration_proxy_l']>dry['tree_rows']['crop_transpiration_proxy_l'])
    check('wet event drainage explicit',wet['tree_rows']['drainage_l']==100 and dry['tree_rows']['drainage_l']==0)
    check('per cropped and gross area denominators not confused',abs(dry['tree_rows']['crop_transpiration_per_crop_m2']*18-dry['tree_rows']['crop_transpiration_proxy_l'])<1e-10)
    check('tree shading reduces light for adjacent crop',dry['tree_rows']['cells'][4]['light_fraction']<1 and dry['open']['cells'][4]['light_fraction']==1)
    return scenarios

def main():
    results={'scope':'Synthetic reference only. No actual species, engineering coefficients, safety claims, field validation or FS25 runtime.',
             'landscape':landscape(),'buffers':buffers(),'alley':alley()}
    results['checks']={'passed':len(checks),'names':checks}
    Path(__file__).with_name('results.json').write_text(json.dumps(results,indent=2,sort_keys=True)+'\n')
    print(f'{len(checks)}/{len(checks)} named checks passed')
if __name__=='__main__': main()
