# Stage 3. invsqrt optimizer (guarded): cut the first stage, rotations and width of the screened winner.
# The guard uses the official verifier on every legal input (the screen); the full 64-shot check follows below.
inv_best = next(c for c in inv_cands if c['status'] == 'PASS')
INV_WIN = dict(name=inv_best['name'], target=inv_best['path'], cost=float(inv_best['screen_cost']),
               source=inv_best['source'])

def propose_invsqrt(budget_s):
    out = INV_DIR / 'openpeach_optimized.kmb'
    r = lib('invsqrt_optimize', path=INV_WIN['target'], out=str(out), budget_s=budget_s, workers=WORKERS,
            passes=['peephole', 'merge', 'rot'], screen=True, min_gain=1.0, work=str(INV_DIR / 'stage3_work'))
    save_json('invsqrt_optimize.json', r)
    for p in r.get('passes', []):
        print('   ', {k: p.get(k) for k in ('name', 'accepted', 'reason', 'modelled_before', 'modelled_after') if k in p})
    info = f"model {r['before'].get('cost')} -> {r['after'].get('cost')}" if r.get('changed') else ''
    return dict(target=str(out), info=info) if r.get('changed') else None

INV_WIN = guarded('invsqrt_optimize', 'invsqrt', INV_WIN, propose_invsqrt,
                  lambda t: lib('screen_invsqrt', path=t, workers=WORKERS, salt=SALT))
def propose_invsqrt_carry(budget_s):
    out = INV_DIR / 'openpeach_carry.kmb'
    r = lib('invsqrt_carry', path=INV_WIN['target'], out=str(out), budget_s=budget_s, workers=WORKERS, screen=False)
    save_json('invsqrt_carry.json', r)
    for p in r.get('passes', []):
        print('   ', {k: p.get(k) for k in ('name', 'accepted', 'reason') if k in p})
    return dict(target=str(out), info=f"model {r['before'].get('cost')} -> {r['after'].get('cost')}") if r.get('changed') else None

INV_WIN = guarded('invsqrt_carry', 'invsqrt', INV_WIN, propose_invsqrt_carry,
                  lambda t: lib('screen_invsqrt', path=t, workers=WORKERS, salt=SALT))
if INV_WIN['target'] != inv_best['path']:
    inv_cands.insert(0, dict(name=INV_WIN['name'], path=INV_WIN['target'], status='PASS', screen_cost=INV_WIN['cost'],
                             source=f"OpenPeach stage 3 on {inv_best['name']}", sha256=sha(INV_WIN['target'])))
print('invsqrt winner after stage 3:', INV_WIN['name'], INV_WIN['cost'], '| elapsed', elapsed())
