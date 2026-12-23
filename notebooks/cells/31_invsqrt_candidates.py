INV_DIR = BUILD / 'invsqrt'
INV_DIR.mkdir(exist_ok=True)
inv_cands = []
if FAST:   # attached files with a published full run: no screen, no rebuild
    for name, p, kind in extra_files('invsqrt'):
        r = trusted_result('invsqrt', p) if kind == 'kmb' else None
        if r:
            inv_cands.append(dict(name=name, path=str(p), source=f"extra input (kmb, trusted: {r['trusted']})",
                                  status='PASS', screen_cost=r['score'], qubits=r['num_qubits'],
                                  toffoli=r['toffoli_count'], sha256=sha(p), trusted=r))
    print(f'FAST: {len(inv_cands)} trusted invsqrt file(s)' + ('' if inv_cands else ': running the full search'))

def atlas_file(rel):
    p = ATLAS / rel
    return p if p.exists() else (Path(str(p) + '.gz') if Path(str(p) + '.gz').exists() else None)

if not inv_cands:
    need(ATLAS, 'QCC Circuit Atlas')
    inv_cands = [dict(name='tony_32.85_generator', path=str(ensure_tony() / 'invsqrt.kmb'), source='Tony Li generator')]

    r = lib('orecord_invsqrt', out=str(INV_DIR / 'orecord_own.kmb'))
    inv_cands.append(dict(name='orecord_own_generator', path=r['out'], source='orecord generator (in this notebook)'))

    kmx_files = sorted({p for p in (ATLAS / 'kmx' / 'invsqrt').glob('*.kmx*')})
    stats = lib('stats', paths=[str(p) for p in kmx_files])['stats']
    narrow = [s for s in stats if 'error' not in s and not s['ops'] and s['qubits'] <= INV_MAX_QUBITS]
    print(f'{len(kmx_files)} Atlas invsqrt sources, {len(narrow)} at <= {INV_MAX_QUBITS} qubits')
    for s in narrow:
        sha12 = Path(s['path']).name.split('.')[0]
        out = INV_DIR / f'atlas_{sha12}.kmb'
        lib('assemble', src=s['path'], out=str(out))
        inv_cands.append(dict(name=f'atlas_{sha12}', path=str(out), source='QCC Circuit Atlas kmx source'))

    if ALLOW_PREBUILT_BINARIES and SYED:
        inv_cands.append(dict(name='syed_prebuilt', path=str(SYED / 'invsqrt.kmb'), source='Syed Asad Ali (prebuilt)'))

    # Stage 1 (baseline parity): extra sources, e.g. the circuits behind the public 33.68 build when attached.
    for name, p, kind in extra_files('invsqrt'):
        out = INV_DIR / f'{name}.kmb'
        if kind == 'kmx':
            lib('assemble', src=str(p), out=str(out))
        else:
            shutil.copyfile(p, out)
        inv_cands.append(dict(name=name, path=str(out), source=f'extra input ({kind}{", prebuilt" if kind == "kmb" else ", assembled here"})'))

    for c in inv_cands:
        r = lib('screen_invsqrt', path=c['path'], workers=WORKERS, salt=SALT)
        c.update(status=r['status'], screen_cost=r.get('score'), qubits=r.get('num_qubits'),
                 toffoli=r.get('toffoli_count'), sha256=sha(c['path']))
        print(f"{c['name']:28s} {c['status']:5s} cost {c['screen_cost'] or float('nan'):12.2f}  q {c['qubits']}", flush=True)
inv_cands.sort(key=lambda c: (c['status'] != 'PASS', c['screen_cost'] or math.inf))
save_json('invsqrt_candidates.json', inv_cands)
show(inv_cands, ['name', 'status', 'screen_cost', 'qubits', 'toffoli', 'source'])
print('elapsed', elapsed())