# Stage 4. dqi optimizer (guarded), on Tony Li's editable stages: (a) qubit renaming onto idle qubits (width),
# (b) Toffolis that exactly uncompute an AND replaced by HMR + CZ (reverse pass), (c) a census of the GF product
# blocks. On Tony's release decoder all three find nothing (peak live = 900 qubits, 0 exact uncomputes), so the stage
# normally reports 'no candidate'. A candidate is kept only if the full 102,400-shot official check passes with a
# lower cost. Nothing here inserts an R (reset).
DQI_WIN = dict(name=CHOSEN['dqi']['name'], target=CHOSEN['dqi']['path'], cost=float(RESULTS['dqi']['score']),
               result=RESULTS['dqi'])

def propose_dqi(budget_s):
    out = BUILD / 'dqi' / 'openpeach_optimized.kmb'
    out.parent.mkdir(parents=True, exist_ok=True)
    r = lib('dqi_optimize', tony_dir=str(TONY / 'dqi'), out=str(out), budget_s=budget_s,
            width=True, reverse=True, gf_mul=True, work_dir=str(BUILD / 'dqi' / 'stage4_work'), keep_work=False)
    save_json('dqi_optimize.json', r)
    for step in r.get('log', [])[:20]:
        print('   ', step)
    return dict(target=str(out), info=str(r.get('after', ''))[:200]) if r.get('changed') else None

DQI_WIN = guarded('dqi_optimize', 'dqi', DQI_WIN, propose_dqi,
                  lambda t: lib('verify_dqi', path=t, workers=WORKERS, salt=SALT))
if DQI_WIN['target'] != CHOSEN['dqi']['path']:
    CHOSEN['dqi'] = dict(name=DQI_WIN['name'], path=DQI_WIN['target'], source='OpenPeach stage 4 on Tony Li generator')
    RESULTS['dqi'] = DQI_WIN['result']
    RESULTS['dqi']['file_sha256'] = {'dqi.kmb': sha(DQI_WIN['target'])}
    save_json('verified_dqi.json', RESULTS['dqi'])
print('dqi winner:', CHOSEN['dqi']['name'], RESULTS['dqi']['score'], '| elapsed', elapsed())
