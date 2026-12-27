# 22 — Physical models, simulation fidelity and machinery research

Status: Phase IV, 2026-11-29. Evidence IDs refer to `10-sources.md`. FS25 is the primary implementation target; real-world models are reference research, not physical-machine operating instructions. This is a screened targeted review, not a full-text systematic review or a calibrated simulator. Retain all v0.3 topics and M01–M18 ownership. No new top-level module.

## 1. Fundamental separation: plant, controller, observer, effect

The physical plant is the actual evolving GIANTS scene and its specialized game mechanics. FAE must command supported actuators, never routinely set vehicle pose or invent completed work. The mathematical twin predicts behavior, the observer corrects its estimates, the controller tracks an approved trajectory, and the backend reports effects. A failed prediction is a reason to slow/replan or request a player, not force the game to match a shadow simulation. A realism effect is a separately enabled, versioned and tested mutation owned by one provider. The headless plant is interchangeable; real-world plant uses measured hardware, different permissions, independent safety and qualified validation. Do not transfer game calibration coefficients to hardware.

| Tier | Intended purpose | Typical model | Evidence needed |
|---|---|---|---|
| T0 observed | Standard preset; maintain playability | Native AI and observed state; conservative learned travel time | Runtime discovery and replay |
| T1 kinematic | Most game planning | SE(2), virtual axle(s), steering/joint geometry; sampled 3D swept bodies | Held-out trajectory/clearance |
| T2 dynamic residual | Loaded or high-slip configurations | Rate-limited actuator, longitudinal response, yaw and slip residual, bounded learned correction | Calibrated excitation and confidence |
| T3 shadow physical | Realistic/research preset | Tire-soil, work/energy/load and soil stress models | Data and sensitivity; no live overwrite |
| T4 independent simulator | Offline research | Chrono/Gazebo or domain-specific physics; sample validated scenarios | Verification and external validation |

Escalate only when a simpler model fails a measured acceptance gate. One machine can use T1 routing and a T2 steering model simultaneously. Model uncertainty is part of every output. Native data from game ground truth is tagged privileged and cannot masquerade as a real sensor.

## 2. Game API evidence and semantic traps

GDN documents v1.20, not all installed v1.25+ builds. Inspect methods and specialize adapters, then probe role/version/timing in a disposable save. Never assume that a public method is a supported arbitrary external actuator.

| Data or effect | Documentary evidence | Test needed |
|---|---|---|
| Body mass and CoM | S136 uses component mass and world-frame CoM; S140 overrides total mass recursively; hard attached items may contribute additional component mass | Compare recursive root, component and cargo accounting, fixed-weight empty and full vehicle, trailer train, hard attach and tension belts. Avoid summing the same cargo/attachment twice. |
| Units | S135 wheel XML describes mass in tonnes; wheel speed derivation in m/s; some state dt in ms | Convert per symbol, not class-wide assumptions; measure speed/time/mass against known configuration. Explicit raw units, frame, timestamp and validity. |
| Wheel physics | S134–S135 contact, ground attributes, sink, friction, suspension, wheel load and steering | Native update phase, server authority, net quantization, observability, missing contact and nil values. |
| Slip | S135 `updateXDriveSpeed` uses smoothed wheel-speed/vehicle-speed ratio, limited to a positive range then offset | Not a signed traction/braking slip estimate. No reverse/near-zero assumption; separately measure signed ground-relative speed and angular velocity if available. Missing and saturated data flagged. |
| Joint and steering | S138–S142, S102/S111 | Derive topology, virtual axle, steering sign/range/rate and attachment transforms from observations. Confirm mode-specific joint limits, fold/extension configuration, articulation direction, supported actions. |
| Motor | S137/S143, S70 | Map normalized inputs to observed speed, acceleration, gear changes, PTO/tool work and consumption; discover whether fuel and energy are exposed, never equate nominal power to delivered work. |
| Marine | S144 plus S130 | Public ship system is sparse, may be only spline infrastructure. Discover actual controllable player vessels and cargo interfaces; don't claim open-water autonomy yet. |
| Aerial | S86 | Mod author describes drone features and batteries, no verified actuation interface; use supported adapter or manual only. |

A change in root object alone is insufficient as cache key. A new tire choice, attach/detach, load fraction, fold position, weather, physics provider or control mode changes the applicable operating regime. Use versioned structural and state signatures; do not create one learned model for every exact fill level.

## 3. Land-motion model families

M03 geometry owns all rigid body frames and joints; M04 motion uses those models for path search/tracking; M11 estimation fits residuals; M09 independently checks conservative envelopes. A domain pack provides geometry/actuator data, not another collision checker.

| Family | Reference geometry | Planning/control candidates | Counterexamples to test |
|---|---|---|---|
| Ackermann/front or rear steer | Rear/virtual axle, curvature mapping, steering slew | Pure pursuit, Stanley, LQR, bounded MPC | Reverse, steep slopes, long overhang, rear-steer forklifts |
| Articulated chassis | Two rigid bodies with hinge; separate wheel constraints | Articulation-aware lattice, local model-aware feedback/MPC [S47,S138] | Wheel loader with raised bucket, steering near limit, lateral drift |
| Multi-axle, crab, all-wheel | Individual wheel orientation/instantaneous center or calibrated steering-mode mapping | Mode-specific motion primitives and feasibility | Shift mode at standstill, four-wheel-steer truck, crab lateral motion |
| Tracked/skid/differential | Left/right speed, effective track separation and slip | Curvature-limited speed, slip-aware observer, feedback | Zero-radius turn with crop damage, slope, rut, large drawbar load [S155] |
| Rigid tool/trailer chain | Segment link graph, axle and coupling frames, virtual axle abstraction | Forward/reverse lattice, analytic terminal connections where valid, chain-specific stabilization [S38] | Double trailer, dolly, semitrailer, steering trailer, hitch on/behind axle |
| Rail | Directed edge and switch state; length, couplers, braking | Space-time segment reservation; stop and berth alignment | Long train fouling crossing, ferry connections, inaccessible switch |
| Crane/loader/excavator | Base and arm joint graph; tool pose/extent; support geometry | Constrained IK, staged motion, reachability, load-aware base repositioning | Closed-link hydraulic mechanism, collision during bucket curl, multiple objects |
| Marine | Free-space 3 DOF or constrained water spline according to game | LOS/heading control, speed and berth constraints | Drift, vessel length, turn clearance, crane cargo shift, shore crossing |
| Aerial | 3D pose, velocity/acceleration, energy, application footprint | Polygon coverage and bounded 3D route; use native flight controller if available | Battery return, changing payload, obstacles at different heights |

Specialized platforms are not equivalent to point masses; an entire assembly sweeps space over time. A trajectory includes version, configuration fingerprint, articulated body transforms, direction, velocity/curvature, resource reservations, time intervals and clearance evidence. Plan for work footprints separately from collision occupancy (a mower may cut through crops but cannot collide with a wall). Dynamic tool/attachment positions affect both.

### Planar analytical reference

For a simple bicycle at signed speed v and wheelbase L, xdot=v cos(psi), ydot=v sin(psi), yawdot=v tan(delta)/L. This is valid only when the axle simplification and low-slip assumption hold. For a parent axle speed v_p and yaw rate w_p, a hitch signed distance h behind that axle, trailer wheelbase l and articulation a=psi_p-psi_t, velocity compatibility yields

- v_t = v_p cos(a) + h w_p sin(a)
- w_t = [v_p sin(a) - h w_p cos(a)]/l.

The hitch's lateral velocity is included; recurse per trailer for ideal single-virtual-axle chains. This does not model steerable dollies, multiple noncoincident axles, flexible bodies, joint stops or slip. For constant straight parent motion with h=0, alpha(t)=2 atan(tan(alpha0/2) exp(-v t/l)). Reverse is locally unstable. The reference test independently verifies this and checks offset recursion; planner must impose geometric/joint feasibility and reject unverified configurations. [S38] is the real-scale research comparison, not the source of these elementary derivations.

### Speed, traction and stability screening

A minimum model for longitudinal force balance is m a = F_drive - F_roll - F_drag - m g sin(theta) - F_tool (signs depend on direction). Traction and actuator limits cannot be inferred from nominal engine kW; at low speed a power-only bound becomes singular. Use observed engine torque/force envelope if available, else infer conservative response by regime. Curvature acceleration magnitude v^2 |kappa| supports a planning speed cap only when combined with observed traction and tracking uncertainty. A simplified stopping feasibility screen for clear distance d, delay t, reserve r and constant effective deceleration a>0 is v t + v^2/(2a) + r <= d. Measure lower-bound braking behavior and latency; include moving obstacles and rear swept footprint. This is not a certificate of safe stopping or safe physical speed.

Static center-of-mass projection onto a support polygon is at best a quasi-static screening tool. S157 investigates dynamic roll, slopes and variable CoM for articulated engineering machines. Game wheel lift, animation-driven arms, cargo motion, suspension and lateral accelerations can violate simple assumptions. If configuration/loads cannot be verified, constrain operation to validated game scenarios or hand over to the player. No real machine rollover limits inferred from this model. Track observed roll, roll rate, wheel contact, articulation, lateral acceleration and load proxy; benchmark slowdowns, collision/rollover incidents and delivery time.

### Swept geometry and feasible time parameterization

Collision candidates: spatial index broad phase; convex pieces or capsules narrow phase; 3D swept volumes for raised implements, bridges, forks and booms. Avoid discrete samples alone: bound maximum translational and rotational displacement between checks; use continuous intersection or conservatively inflated swept occupancy, with robust contact tolerances. Use adaptive subdivisions and cap compute; if a bound cannot be established, do not mark clear. Separate navigation width from measured lateral body extent. Trajectory speed uses acceleration, jerk, actuator slew, stop/reverse and service positioning; avoid speed/steering discontinuities at handoff. Check grade and overhead as well as lateral width. M07 reserves the same swept geometry, not a second route graph.

## 4. Tire, terrain, soil and work interaction

S158 compares empirical, constitutive and numerical models of tire/tool interaction. S159 discusses pressure/sinkage p=(kc/b+kphi) z^n and shear stress tau=(c+p tan(phi))(1-exp(-j/K)) under the respective simplifying assumptions; these are parameterized empirical relationships, not universal ground truths. Need stress/pressure data, sinkage, shear displacement, wheel geometry, moisture/soil type and units; do not fit all parameters from gameplay slip alone. Chrono SCM [S160] implements a parameterized deformable terrain model, useful as offline research reference (S18 already covers parent project). FEM, DEM, MPM and coupled multibody simulations are candidates for future offline design/soil research, not default in-game frame loop. Investigate primary benchmark datasets and constitutive test methods before selecting numerical packages.

Game-first order: (a) estimate measured effective slip/steering/traction/brake envelope by surface, moisture, slope, tire and load; (b) improve planner via bounded penalties and speed/time forecasts; (c) retain soil-compaction shadow for long-term agronomy; (d) optionally integrate an existing realism effect; (e) add a new effect only with explicit benefit and compatibility. Game wetness is not automatically volumetric water content or soil strength. Crop damage, visual rutting, mechanical sinkage, topsoil stress and subsoil compaction are different effects. S161 reports different sensitivities of depth-specific stress to wheel loads and inflation pressure; its empirical rules are not universal and need context. S13 Soil2Cover remains coverage comparator. Consider Terranimo/SoilFlex only after accessible documentation, data and license review; they are not yet selected dependencies.

Soil risk representation: spatial tile by depth band with timestamp, moisture proxy, material uncertainty, contact pass count, loads and model version. Define a calibrated nonnegative risk index, not invented kPa. Account for repeated axle passes, wheel overlap, headland patterns, controlled-traffic lanes. M12 owns shadow soil state and effect providers; M05 generates routes using it; M08 weighs operational deadlines, soil penalty and yield forecast. Weather/crop research remains future phase. No automatic changes to tire physics or actual yields merely because a proxy increases.

## 5. Energy, power, duty cycle and maintenance

Distinguish actual FS consumption, modeled fuel/energy and real data; never debit shadow fuel from the game twice. Separate drawbar power Fv, PTO torque*angular speed, hydraulic pressure*volume flow, electrical load and auxiliaries. Full plant consumption depends on combined load, engine efficiency, gear/engine speed and idle. Use interpolation of measured operating points or small regressors with uncertainty; no extrapolation beyond support. DLG PowerMix [S162] has 14 test cycles including mixed PTO, hydraulic and drawbar loads; Nebraska reports [S163] and partial-load modeling [S164] are useful independent reference data sources. Obtain machine-specific actual data and license review before distributing curves. FS25 game economy may normalize fuel and time differently; measure by wall/sim clock and distance/work. Add material/tire wear, planned service, charging/refueling and downtime to planner cost. M08 schedules service physically through M06; M11 predicts performance; no independent fuel scheduler.

Hydraulics: use measured joint limits/rates, actuation delay and coupling, not model hydraulic valve design from a graphical animation. Physical research model can include flow sharing, cylinder volume, force, pressure limits and load holding after separate validated data. For game forklifts/cranes, first discover which controls are exposed. The same tool may be moved by native interactive animation or physics, and those have different observable effects. Avoid overriding user wheel/pedal or joystick input. Optional assisted positioning and GPS must leave player agency intact.

## 6. Loading and manipulation

Use one joint-graph interface: forward transform, Jacobian, constraints, tool pose, reachable set and observed attachment/cargo state. Numerical IK candidate [S165] solves pose error locally; add damped least squares, joint/rate limits and collision checking. For local target error e and Jacobian J, candidate dq=J^T (JJ^T+lambda^2 I)^-1 e; this is a proposal, not collision-free motion or a guarantee of reachability. Constrained QP or nonlinear solver when needed, bounded iterations and explicit infeasibility. Test singular configurations, tool obstacles, closed linkage geometry, cargo size/rotation, load-dependent motion. For cranes, hook pendulation, reach and support state matter; game may implement only some effects. S45 loader-cycle world models, S48 forestry grasp benchmark and S47 articulated loader MPC are comparison baselines, not one giant new learned controller.

Reusable operation sequence: reserve load zone and item → approach → establish stable base/verified configuration → align tool → engage grasp or supported attachment → verify actual custody → transport with load-dependent footprint → release at allowed pose → reconcile outcome. Physical logs, pallets, bales, containers, loose material and animals retain appropriate distinct identity/quantity types under M06. No autoload teleport for normal logistics; if native game effect is instantaneous but requires contact, model observed affordance and duration, disclose it. Manual/assisted fallback is mandatory for unknown control.

## 7. Marine, rail, aerial and non-farming coverage

S166 supplies marine craft examples (line-of-sight, integral LOS, disturbance filtering and positioning). A candidate free-water shadow model uses planar pose eta=(x,y,heading), body velocity nu=(surge,sway,yaw rate), etadot=R nu and M nudot+C(nu)nu+D(nu)nu=tau+disturbance. Parameters must be fitted or measured; not required when native transport follows splines. Actual player boat actuation and DLC access unproven [S144,S130]. Preserve manual vessels and recreation. Test berth alignment, docking, loading at waterline, cargo crane clearance and multimodal scheduling. Same M07 reservations as rail but geometry/speed models differ.

Rail/ferry: constrained path positions, track length and rear occupancy, switch state, capacity, crossings and timed departure; no need to apply car steering to trains. Respect native ownership and mission permissions. Prior research S128 and S115 provide comparison.

For aerial missions, distinguish scouting footprint, spray/seed application footprint, delivery and cinematic observation. S167 gives smooth polynomial trajectory reference; S168 optimizes uniformity of actual spray coverage, which is not equivalent to visiting every cell. Preserve battery reserve, return/charge/refill jobs and 3D obstacle constraints. Ground-base location and service capacity matter more than fastest individual drone path. Native/mod flight abstraction may accept only mission waypoints rather than low-level actuators. Do not impose unverified aerodynamic dynamics on FS25; research flight backend later. Real drone operations require their own aviation, environmental and safety review, never infer permission from gameplay.

Construction, forestry, pallet yards, ports, municipal work, maintenance and other activities use exactly the same model selection, motion, authority, task/custody and scheduling contracts. Unknown activity stays observable or human-driven. Full coverage objective is preserved; this phase adds physical evidence, not new verified operations.

## 8. Existing mods and conflict resolution

S145–S151 are author claims. They must be profiled independently and in pairs against native behavior before recommending integration. Track provider and scope per effect: traction/friction, weight, terrain wetness, sink, tire appearance, steering/braking, control bindings. If two mods mutate the same effect, refuse FAE's own mutation by default and warn of unresolved interference. Reading both is permissible if semantics are distinguished. Never disable a user's mod silently or change an existing save without backup and informed consent. Standard profile must work without these mods. Realistic preset may select compatible providers, not indiscriminately stack them. Record game/mod versions and input device modes, prioritize player feel as well as autonomy metrics. See `design/23-adaptive-machine-contract.md` and `validation/24-phase-IV-gates.md`.
