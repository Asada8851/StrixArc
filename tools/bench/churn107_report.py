#!/usr/bin/env python3
"""Read-only diagnostic report. No panel-FPS estimate or frame-level BO causation claim."""
from pathlib import Path
import argparse
import json
import math
import re

TRIALS='w1 w2 w3 w4 c1 bws1 bws2 c2 c3 bdk1 bdk2 c4 pws1 pdk1 pws2 pdk2'.split()
COUNTERS='nvaccel_iop_ok nvaccel_iop_gap1 nvaccel_iop_gap2 nvaccel_iop_gap3 nvaccel_iop_gap4 nvaccel_iop_phase_us_sum phxfb_vbl_n phxfb_vbl_late_us_sum nvaccel_surface_gpu_marks nvaccel_surface_gpu_waits nvaccel_surface_gpu_timeouts nvaccel_surface_pageoffs nvaccel_surface_pageoff_waits nvaccel_iop_vsync_waits nvaccel_iop_vsync_late nvaccel_iop_gpu_fail nvaccel_iop_gpu_busy phxscanout_copies phxscanout_us_sum phxscanout_gpuwait_us phxscanout_gpulate phxscanout_lock_us phxscanout_flipwait_us phxscanout_flipwaits phxscanout_map_us phxscanout_sdma_us phxscanout_verify_us phxscanout_mismatch phxvcn_ack_miss'.split()

def kv(line):
    pairs=re.findall(r'(\w+)=([^\s;]+)',line)
    assert len(pairs)==len(dict(pairs)), 'duplicate field'
    return dict(pairs)

def integer(value):
    assert re.fullmatch(r'\d+',value), f'invalid unsigned integer: {value}'
    return int(value)

def point(line):
    v=kv(line)
    for k in COUNTERS:v[k]=integer(v[k])
    for k in ['read_begin','read_end','clock']:
        v[k]=float(v[k]);assert math.isfinite(v[k])
    assert v['read_begin']<=v['clock']<=v['read_end']
    return v

def kernel(path):
    lines=path.read_text().splitlines();h=kv(lines[0]);s=kv(lines[-1])
    assert h['version']=='3' and h['pid']==h['mode']=='0'
    assert s['consistent']=='1' and s['seq_begin']==s['seq_end'] and s['active_before']==s['active_after']=='0'
    rows={}
    for line in lines[1:-1]:
        r=kv(line);key=(r.pop('mode'),r.pop('op'),r.pop('kind'),r.pop('bin_max'))
        assert key not in rows
        rows[key]={k:integer(v) for k,v in r.items()}
    return integer(h['dropped']),rows

def plugin(lines,pid,trial):
    result={'complete':False,'no_compile_observed':False,'reason':'missing/PID-mismatched marker'}
    rows={}
    for which in ['start','end']:
        pattern=rf'^pid {pid} NVMTL: statsnow churn107-{trial}-{which} (.*)$'
        matches=[m.group(1) for l in lines if (m:=re.match(pattern,l))]
        if len(matches)!=1:
            if len(matches)>1:result['reason']='duplicate marker'
            return result
        tokens=matches[0].split()
        if len(tokens)%2:return {**result,'reason':'malformed marker'}
        r=dict(zip(tokens[::2],tokens[1::2]))
        if len(r)*2!=len(tokens):return {**result,'reason':'duplicate marker field'}
        try:
            rows[which]={k:float(r[k]) for k in ['tex','tex_ms','rpipe','xlate','lowmiss','gpu_ms','fwm_ms','fwo_ms']}
            if any(not math.isfinite(x) or x<0 for x in rows[which].values()):raise ValueError()
        except (KeyError,ValueError):return {**result,'reason':'missing/invalid marker field'}
    delta={k:rows['end'][k]-v for k,v in rows['start'].items()}
    if any(x<0 for x in delta.values()):return {**result,'reason':'counter regression'}
    return {'complete':True,'no_compile_observed':all(delta[k]==0 for k in ['rpipe','xlate','lowmiss']),
            'deferred_boundaries':True,'delta':delta}

def report(root):
    assert (root/'churn107-status.log').read_text().startswith('completed=1;'), 'incomplete run'
    plan=[kv(l) for l in (root/'churn107-plan.log').read_text().splitlines()]
    assert [p['trial'] for p in plan]==TRIALS, 'missing/duplicate/out-of-order trials'
    restore=kv((root/'profile-restore.log').read_text().splitlines()[-1])
    assert restore['actual_mode']==restore['actual_pid']==restore['zero_check']==restore['pte']=='0', 'failed restore'
    plugin_lines=(root/'plugin-window.log').read_text(errors='replace').splitlines() if (root/'plugin-window.log').exists() else []
    plugin_status=(root/'plugin-status.log').read_text()
    plugin_usable='readable=1 truncated=0' in plugin_status
    trials=[]
    for p in plan:
        t=p['trial'];role=p['role'];target=p['target']
        expected='warmup' if t.startswith('w') else 'bo' if t.startswith('b') else 'profile' if t.startswith('p') else 'clean'
        assert role==expected and p['validation']=='automatic_unverified'
        if role in ['bo','profile']:assert target in ['WS','Dock'] and p['pid']==p['ws' if target=='WS' else 'dock']
        else:assert target=='none' and p['pid']=='0'
        click=kv((root/f'click-{t}.log').read_text());assert click['click_rc']=='0'
        close=kv((root/f'close-{t}.log').read_text());assert close['escape1_rc']==close['escape2_rc']=='0'
        status=kv((root/f'capture-status-{t}.log').read_text());assert status['timeline_exit']==status['profile_exit']=='0'
        if role=='profile':
            assert (root/f'sample-{target}-{t}.log').stat().st_size>0
            assert kv((root/f'sample-status-{t}.log').read_text())['sample_exit']=='0'
        a=point((root/f'counters-before-{t}.log').read_text());b=point((root/f'counters-after-{t}.log').read_text())
        dt=b['clock']-a['clock'];assert dt>0
        delta={k:b[k]-a[k] for k in COUNTERS};assert all(x>=0 for x in delta.values()), 'counter regression'
        points=[point(l) for l in (root/f'timeline-{t}.log').read_text().splitlines()]
        assert len(points)==22 and [integer(x['sample']) for x in points]==list(range(22))
        for x,y in zip(points,points[1:]):
            assert y['read_begin']>=x['read_end']
            assert all(y[k]>=x[k] for k in COUNTERS)
        da,ra=kernel(root/f'kernel-before-{t}.log');db,rb=kernel(root/f'kernel-after-{t}.log')
        assert db>=da
        rows=[]
        for key in sorted(set(ra)|set(rb)):
            va,vb=ra.get(key,{}),rb.get(key,{})
            assert not va or set(va)==set(vb), 'missing BO fields'
            d={k:vb[k]-va.get(k,0) for k in vb};assert all(x>=0 for x in d.values())
            if not any(d.values()):continue
            assert d['zero_checked']==d['zero_skipped']==d['zero_fallback']==0, 'unexpected zero-check activation'
            assert role=='bo' and key[0]=='1', 'BO recording in non-BO trial'
            errors=d['create_err']+d['free_err']
            count=d['create_ok'] if key[1]=='create' else d['free_ok']
            r={'op':key[1],'kind':key[2],'bin_max':int(key[3]),'counts_and_totals':d,'errors':errors,
               'body_mean_ms':d['body_ns']/count/1e6 if count and not errors and db==da else None}
            rows.append(r)
        entry={'trial':t,'role':role,'target':target,'automatic_unverified':True,'counter_window_s':dt,
            'transactions_per_s_NOT_panel_fps':delta['nvaccel_iop_ok']/dt,'counter_deltas':delta,
            'bo_rows':rows,'bo_dropped_increment':db-da,'bo_boundaries_approximate':True,
            'bo_error_rows':sum(r['errors']>0 for r in rows),
            'new_health_errors':any(delta[k]>0 for k in ['nvaccel_surface_gpu_timeouts','nvaccel_iop_gpu_fail','phxscanout_mismatch','phxvcn_ack_miss'])}
        for who in ['WS','Dock']:
            entry['plugin_'+who]=plugin(plugin_lines,p['ws' if who=='WS' else 'dock'],t) if plugin_usable else {'complete':False,'no_compile_observed':False,'reason':'plugin file unavailable/truncated'}
        trials.append(entry)
    return {'valid_complete_run':True,'health_clean':not any(t['new_health_errors'] for t in trials),
        'hardware_build_expected':58,'panel_fps_measured':False,
        'frame_level_bo_causation_proven':False,'trials':trials}

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('directory',type=Path);args=parser.parse_args()
    try:print(json.dumps(report(args.directory),indent=2))
    except (AssertionError,ValueError,KeyError,OSError) as e:
        print(json.dumps({'valid_complete_run':False,'error':str(e)}));raise SystemExit(1)
