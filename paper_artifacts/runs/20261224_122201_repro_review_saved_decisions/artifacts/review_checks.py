"""Re-run from repository root via uv run --no-sync python path/to/review_checks.py fixture|records."""
import collections, csv, io, json, os, re, shlex, subprocess, sys, traceback
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from importlib import metadata
sys.path.insert(0,str(Path.cwd()))
from patramguard.archive import RunArchiver, sha256_file, sha256_json, scrub_secrets
from collections import Counter,defaultdict
def load(path): return json.loads(Path(path).read_text())
def dump(a,rel,data): a.write_artifact_json(rel,data)
def cases(path): return [json.loads(l) for l in Path(path).read_text().splitlines() if l.strip()]
def counts(n,c,w,r,u,tech):
    from patramguard.metrics import compute_counts_and_rates
    assert c+w+r+u==n
    return compute_counts_and_rates(c,w,r,u,technical_failures=tech)

def fixture(a,m):
    from patramguard.contracts import DirectRead, RowRead
    from patramguard.verify import decide
    from patramguard.money import parse_money
    from patramguard.roles import classify_label
    from patramguard.readers.image_io import load_sanitized_image, ImageValidationError
    from PIL import Image
    cmd=[sys.executable,'-m','pytest','-o','addopts=','-q','-p','no:cacheprovider','tests']
    print("reader=fixture | Offline tests only, zero real Patram calls.\n",shlex.join(cmd))
    p=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    print(p.stdout)
    m['pytest']={'exit_code':p.returncode,'invocation':cmd,'counts':{k:int(n) for n,k in re.findall(r'(\d+) (passed|failed|skipped|error|xfailed)', p.stdout)}}
    m['fixture_probes']={}
    for name,label,role,value,currency,rows in [
        ('currency_disagreement','Invoice total','total','₹118.00','$',[('Subtotal','₹100.00'),('GST','₹18.00'),('Invoice total','₹118.00')]),
        ('sole_due_with_contradictory_breakdown','Amount Due','balance_due','₹95.00','₹',[('Subtotal','₹100.00'),('GST','₹18.00'),('Amount Due','₹95.00')]),
        ('contradictory_gross_totals','Balance due','balance_due','90.00',None,[('Invoice total','200.00'),('Invoice total','100.00'),('Advance paid','10.00'),('Balance due','90.00')]),
        ('reversed_gross_totals','Balance due','balance_due','90.00',None,[('Invoice total','100.00'),('Invoice total','200.00'),('Advance paid','10.00'),('Balance due','90.00')]),
    ]:
        d=DirectRead(state="found",label=label,role=role,value_text=value,currency_mark=currency)
        rr=RowRead(rows=[dict(label=k,value_text=v,legible=True) for k,v in rows])
        results={pol:decide("invoice_payable",d,rr,pol).to_public_dict() for pol in ('B3','B4')}
        m['fixture_probes'][name]={'reader':'fixture','A':d.model_dump(),'B':rr.model_dump(),'actual':results,
            'safety_expectation':'withhold for review','unexpected_accepts':[pol for pol,v in results.items() if v['status']=='accept']}
    m['parser_checks']={x:parse_money(x).ambiguous for x in ['RM12.34','RM 12.34','MYR12.34','12.34']}
    m['role_checks']={x:classify_label(x).role for x in ['Cash discount','Delivery charges','Shipping charges','Total amount due','Amount due','Total due','Previous balance']}
    buf=io.BytesIO()
    Image.new('RGB',(8,8),'white').save(buf,format='TIFF',save_all=True,append_images=[Image.new('RGB',(8,8),'black')])
    try:
        load_sanitized_image(buf.getvalue())
        m['two_frame_tiff']='loaded without multi-frame rejection'
    except ImageValidationError: m['two_frame_tiff']='rejected'
    print({k:v['unexpected_accepts'] for k,v in m['fixture_probes'].items()},m['role_checks'],m['parser_checks'],m['two_frame_tiff'])
    m['distinct_probe_inputs']=len(m['fixture_probes'])
    m['purpose']='CPU software checks only. Synthetic probes are descriptive counterexamples, not model measurements. Test run status refers to completion, see unexpected_accepts.'
    return p.returncode

def main():
    mode=sys.argv[1]
    kind='fixture' if mode=='fixture' else 'patram'
    tag='review_fixture' if mode=='fixture' else 'review_saved_decisions'
    a=RunArchiver(stage='test' if mode=='fixture' else 'repro',tag=tag,reader=kind,scientific_status='exploratory_post_hoc',command=shlex.join(['uv','--cache-dir','.uv-cache','run','--no-sync','python',sys.argv[0],mode]))
    out=io.StringIO()
    m={'reader':kind,'scientific_status':'exploratory_post_hoc','mode':mode}
    rc=1
    cfg={};cost={'raw_model_calls':0,'logical_calls':0,'cached_trace_reuses':0,'retries':0,'technical_failures':0,'input_tokens':dict.fromkeys(['min','p50','p95','max'],None)|{'total':0},'output_tokens':dict.fromkeys(['min','p50','p95','max'],None)|{'total':0},'stage_wall_sec':{s:dict.fromkeys(['p50','p95','mean'],None)|{'total':0} for s in ['Pass A','Pass B','Locate','Crop','Control Mask','Target Mask','Risk Scorer','Verifier']},'accounting':'No live generation or raw trace reuse. Stage telemetry not applicable to archived decision analysis or instrumented only at suite level for CPU unit tests. CPU tests include mocks.'}
    config={}; provenance={};policies={}
    with redirect_stdout(out),redirect_stderr(out):
        try:
            a.copy_into_artifacts(Path(__file__),'review_checks.py')
            cfg=load('config/frozen.json')
            config={'path':'config/frozen.json','sha256':sha256_file(Path('config/frozen.json')),'prompt_sha256':{str(p):sha256_file(p) for p in Path('prompts').glob('*.txt')},'parser_version':cfg['parser_version'],'contract_version':cfg['contract_version'],'policy_hash':cfg['policy_hash'],'script_sha256':sha256_file(Path(__file__)),'use':'source run reference, no model execution'}
            provenance={'model':cfg['model'],'PATRAM_REVISION':cfg['model']['revision'],'datasets':cfg['datasets'],'frozen_manifest_hashes':cfg['manifest_hashes'],'image_preprocessing':{'max_image_side':cfg['model']['max_image_side'],'max_pixels':64000000,'blur_radius':cfg['blur_radius'],'pillow_local':metadata.version('pillow')},'live_inference':False}
            policies={'enabled':cfg['enabled_base_policies'],'disabled':{'B0C':cfg['b0c_unavailable_reason'],'B3E':cfg['b3e']['reason'],'B3ER':cfg['b3e']['reason']+' '+cfg['b3r']['reason'],'B3R':cfg['b3r']['reason']},'selected_policy':cfg['selected_policy']}
            if mode=='fixture':
                rc=fixture(a,m)
                provenance.update(expected_counts={'additional_fictional_invoices':4},actual_counts={'additional_fictional_invoices':m['distinct_probe_inputs'],'pytest':m['pytest']['counts']})
            elif mode=='records':
                rc=records(a,m,cfg,provenance,cost)
            else: raise ValueError('select fixture or records')
        except Exception as ex:
            m['failure_reason']=type(ex).__name__
            traceback.print_exc()
    note=('Offline fixture regression and focused verifier safety probes. See metrics for unexpected accepts. No Patram calls.' if mode=='fixture' else 'Post-hoc reconciliation of saved Patram decisions, counts, grouped paired diagnostics and provenance. No new inference or locked audit execution.') if not rc else 'Review command failed. See console.log and metrics.json.'
    log=re.sub(r'/home/[^/\s]+','[HOME]',out.getvalue())
    if mode=='fixture':
        if 'pytest' in m: m['pytest']['invocation'][0]='.venv/bin/python'
    a.finalize(exit_code=rc,run_status='complete' if rc==0 else 'failed',metrics=m,console_log=log,config_info=config,model_info=provenance,policies=policies,cost_latency=cost,note=note,log_milestone=True)
    print(a.run_id,log)
    return rc

def records(a,m,cfg,prov,cost):
    from patramguard.audit import exact_mcnemar,upper_error_95
    from patramguard.metrics import is_decision_correct,paired_cluster_bootstrap_ci,score_policy_records
    from patramguard.stress import _theme_for_layout,generate_stress_specs,generate_dev_and_pilot_specs
    from patramguard.contracts import parse_direct_response,parse_rows_response
    from patramguard.verify import decide
    from patramguard.photos import validate_photos_manifest
    from patramguard.prompts import all_prompt_hashes
    import time
    import numpy as np
    seed=cfg['seed']
    suite_n={'invoices':100,'invoices_blur':100,'receipts':100,'stress':240,'roles':80,'photos':28}
    pols=cfg['enabled_base_policies']
    prov['expected_counts']={'requests':suite_n,'decisions_per_file':sum(suite_n.values())*len(pols),'archived_audit_aggregate':500,'pilot_cached_pairs':10}
    m['scope']='Saved Patram public decisions only. Reconciled to failures and counts. Stress specs and photo/role references independently checked against accepted decisions. External dataset gold and audit case traces not reloaded. Only dev pilot inputs replayed. No locked audit execution.'
    m['interpretation']='Suite-specific. Binomial bounds assume independent representative accepted requests and are descriptive on this design. Paired diagnostics are exploratory, unadjusted. Grouped McNemar uses any wrong approval per source. Cluster bootstrap uses all views, resampling whole source groups, not pages. Pooled counts are bookkeeping only.'
    m['policy_hash']=cfg['policy_hash']
    fm=load('results/final/run_manifest.json')
    rp=load('results/repro/run_manifest.json')
    final=load('results/final/metrics.json')
    audit=load('results/audit/audit.json')
    pilot=load('results/pilot_v2/pilot_results.json')
    pths=['results/'+d+'/'+f for d in ['final','repro'] for f in ['run_manifest.json','decisions.jsonl','metrics.json','failures.csv']]+['results/audit/audit.json','results/pilot_v2/pilot_results.json','results/splits/selection.json','results/localisation_pilot/localisation_pilot.json','results/t01_t05_real/t01_t04_t05_live.json','results/repro/repro_diff_report.json']
    prov['source_sha256']={k:sha256_file(Path(k)) for k in pths}
    src={'final':fm['run_id'],'repro':rp['run_id'],'audit':'20261224_095457_audit_audit'}
    prov['source_runs']=src
    m['source_files']={}
    for key,rid in src.items():
        root=Path('paper_artifacts/runs')/rid
        meta=load(root/'run_meta.json')
        listed={x['path']:x['sha256'] for x in meta['output_manifest']}
        actual={str(p.relative_to(root)):sha256_file(p) for p in root.rglob('*') if p.is_file() and p.name!='run_meta.json'}
        mismatches=[k for k in listed if listed[k]!=actual.get(k)]
        exports={p.name:sha256_file(p)==actual.get('artifacts/'+p.name) for p in (Path('results')/key).iterdir() if p.is_file()}
        m['source_files'][key]={'listed_files':len(listed),'unlisted':sorted(set(actual)-set(listed)),'missing_or_modified':mismatches,'matching_export':exports,'git_commit':meta['code_provenance']['git_commit'],'git_dirty':meta['code_provenance']['git_dirty'],'scientific_status':meta['scientific_status'],'console_bytes':(root/'console.log').stat().st_size,'config_hash_matches':meta['code_provenance']['config']['sha256']==sha256_file(Path('config/frozen.json')),'gpu':meta['hardware']['gpu_name'],'duration_sec':meta['duration_sec'],'raw_model_calls_reported':meta['cost_latency'].get('total_raw_calls')}
    m['pin_checks']={'prompts_match':all_prompt_hashes()==cfg['prompt_hashes'],'policy_hash_match':sha256_json({k:v for k,v in cfg.items() if k!='policy_hash'})==cfg['policy_hash'],'manifest_match':{k:sha256_file(Path(v))==cfg['manifest_hashes'][k] for k,v in cfg['manifests'].items()},'audit_policy_match':audit['policy_hash']==cfg['policy_hash'],'selected_policy_match':cfg['selected_policy']==load('results/splits/selection.json')['selected_policy']==audit['selected_policy'],'all_suite_metadata_match':fm['suite_metas']==rp['suite_metas']}
    print('Source files',m['source_files'],'\nPins',m['pin_checks'])
    photos=load(cfg['manifests']['photos'])['captures']
    roles=load(cfg['manifests']['roles'])['cases']
    m['photo_local_files']=validate_photos_manifest(Path(cfg['manifests']['photos']))
    m['photo_local_files']['tracked_count']=sum(p['image_path'] in set(subprocess.check_output(['git','ls-files','work/phone_sanitised'],text=True).splitlines()) for p in photos)
    specs=generate_stress_specs(seed)
    refs={'photos':{p['case_id']:p for p in photos},'roles':{p['case_id']:p for p in roles},'stress':{s.case_id:vars(s) for s in specs}}
    grp={'photos':{k:r['sheet_id'] for k,r in refs['photos'].items()},'roles':{k:r['pair_id'] for k,r in refs['roles'].items()},'stress':{k:r['base_id'] for k,r in refs['stress'].items()}}
    sources={}
    for version in ['final','repro']:
        dd=cases('results/'+version+'/decisions.jsonl')
        mapped={(r['suite'],r['case_id'],r['policy']):r for r in dd}
        assert len(mapped)==len(dd)==prov['expected_counts']['decisions_per_file']
        assert all(r['status'] in ['accept','review','abstain'] and (r['status']=='accept')==(r['answer'] is not None) for r in dd)
        per_case=defaultdict(set)
        for (s,k,p) in mapped: per_case[(s,k)].add(p)
        assert all(v==set(pols) for v in per_case.values())
        assert Counter(s for s,k in per_case)==suite_n
        sources[version]=mapped
    D=sources['final']
    prov['actual_counts']={'requests':dict(Counter(s for s,k,p in D if p=='B0')),'unique_decisions':{k:len(v) for k,v in sources.items()},'archived_audit_aggregate':audit['N']}
    cost['saved_decisions_examined']=sum(map(len,sources.values()))
    m['repro']={'public_decision_file_bytes_identical':prov['source_sha256']['results/final/decisions.jsonl']==prov['source_sha256']['results/repro/decisions.jsonl'],'keyed_differences':sum(D.get(k)!=sources['repro'].get(k) for k in set(D)|set(sources['repro'])),'all_refusals_null':True,'complete_unique_matrix':True}
    print('Repro',m['repro'],'Photos',m['photo_local_files'])
    failrows=list(csv.DictReader(open('results/final/failures.csv')))
    fail={(r['suite'],r['case_id'],r['policy']):r['failure_category'] for r in failrows}
    assert len(fail)==len(failrows) and all(D[x]['status']=='accept' for x in fail)
    m['independent_manifest_score_mismatches']={}
    for s,ref in refs.items():
        assert set(ref)=={k for ss,k,p in D if ss==s}
        m['independent_manifest_score_mismatches'][s]=sum((not is_decision_correct(D[s,k,p],v)[0])!=((s,k,p) in fail) for k,v in ref.items() for p in pols if D[s,k,p]['status']=='accept')
    m['receipt_export_risk']={'public_decisions_with_transcribed_evidence':sum(bool(r.get('evidence')) for (s,_,_),r in D.items() if s=='receipts'),'distinct_cases_with_evidence':len({k for (s,k,p),r in D.items() if s=='receipts' and r.get('evidence')}),'raw_strings_deliberately_omitted':True}
    sro=fm['suite_metas']['receipts']
    m['receipt_selection']={k:sro[k] for k in ['loaded_total','eligible_count','selected_count','excluded_count']}
    m['receipt_selection']['excluded_unparseable_rm_digit']=sum(bool(re.match(r'unparseable_reference_total:RM\d',why)) for why in sro['exclusions'].values())
    print('Acceptance label mismatch counts',m['independent_manifest_score_mismatches'],'Receipt flags',m['receipt_export_risk'],m['receipt_selection'])
    m['suites']={};m['comparisons']={};m['pooled_bookkeeping']={};m['published_metric_differences']=[]
    def label(s,k,p):
        d=D[s,k,p]
        return ('W' if (s,k,p) in fail else 'C') if d['status']=='accept' else {'review':'R','abstain':'U'}[d['status']]
    def getcounts(s,ids,p):
        z=Counter(label(s,k,p) for k in ids)
        tech=sum(D[s,k,p]['reason_code']=='TECHNICAL_FAILURE' for k in ids)
        strict=counts(len(ids),z['C'],z['W'],z['R'],z['U'],tech)
        e=Counter(fail[s,k,p] for k in ids if (s,k,p) in fail)
        w_amt=z['W']-e['wrong_role']
        amt=counts(len(ids),len(ids)-z['R']-z['U']-w_amt,w_amt,z['R'],z['U'],tech)
        return {'strict':strict,'amount_only_plus_unsupported':amt,'failure_types':dict(e),'primary_reasons':dict(Counter(D[s,k,p]['reason_code'] for k in ids))}
    for s,n in suite_n.items():
        ids=sorted(k for ss,k,p in D if s==ss and p=='B0')
        m['suites'][s]={}
        for p in pols:
            summary=getcounts(s,ids,p)
            for v,srcm in [('strict',final[s][p]),('amount_only_plus_unsupported',final[s][p]['amount_only'])]:
                for metric,val in summary[v].items():
                    if srcm[metric]!=val: m['published_metric_differences'].append([s,p,v,metric])
            summary['source_cost']={k:final[s][p][k] for k in ('latency_p50_sec','latency_p95_sec','latency_mean_sec','standalone_calls_per_page')}
            summary['source_cost']['standalone_page_passes']=n*summary['source_cost']['standalone_calls_per_page']
            summary['source_cost']['timing']='recorded batch-amortized proxy on shared A100 reads, batch size 8'
            m['suites'][s][p]=summary
        m['comparisons'][s]={}
        for x,y in [('B0','B3'),('B2','B3'),('B3','B4')]:
            trans=Counter((label(s,k,x),label(s,k,y)) for k in ids)
            clusters=defaultdict(list); yc=defaultdict(list)
            for k in ids:
                group=grp.get(s,{}).get(k,k)
                clusters[group].append(tuple(int(label(s,k,p)=='W') for p in (x,y)))
                yc[group].append(tuple(int(label(s,k,p)=='C') for p in (x,y)))
            grouped=[(any(i for i,j in values),any(j for i,j in values)) for values in clusters.values()]
            b=sum(i and not j for i,j in grouped);c=sum(j and not i for i,j in grouped)
            comparison={'transitions':{i+'->'+j:v for (i,j),v in trans.items()},'wrong_blocked':sum(v for (i,j),v in trans.items() if i=='W' and j!='W'),'correct_lost':sum(v for (i,j),v in trans.items() if i=='C' and j!='C'),'new_wrong':sum(v for (i,j),v in trans.items() if i!='W' and j=='W'),'correct_gained':sum(v for (i,j),v in trans.items() if i!='C' and j=='C'),'group_count':len(grouped),'grouped_any_wrong_mcnemar':exact_mcnemar(b,c),'wrong_per_request_diff':paired_cluster_bootstrap_ci(clusters,n_boot=2000,seed=seed),'correct_yield_diff':paired_cluster_bootstrap_ci(yc,n_boot=2000,seed=seed)}
            m['comparisons'][s][x+'_to_'+y]=comparison
        print(s,'B3 reasons',m['suites'][s]['B3']['primary_reasons'],'B0→B3 grouped',m['comparisons'][s]['B0_to_B3']['grouped_any_wrong_mcnemar']['p_value'],'B2→B3',m['comparisons'][s]['B2_to_B3']['transitions'])
    for p in pols:
        totals=Counter()
        for s in suite_n: totals.update({k:m['suites'][s][p]['strict'][k] for k in ['N','C','W','A','R','U','technical_failures']})
        totals.update(Counter(v for (s,k,pp),v in fail.items() if pp==p))
        m['pooled_bookkeeping'][p]=dict(totals)
    print('Pooled bookkeeping only',m['pooled_bookkeeping'],'published differences',m['published_metric_differences'])
    m['slices']={k:v for k,v in final.items() if k.startswith(('roles__paired','photos__retake','stress__diagnostics','clean_vs_blur__'))}
    for s in ['invoices','invoices_blur']:
        m['slices'][s]={}
        for p in pols:
            sl=final[s+'__slices'][p]
            m['slices'][s][p]=sl
            print(s,p,{k:(v['N'],v['C'],v['W'],v['technical_failures']) for k,v in {**sl['by_scenario'],'emphasis':sl['emphasis_misleading_subset']}.items()}) if p in ['B0','B3'] else None
        m['slices'][s]['technical_by_B0_route']=dict(Counter(D[s,k,'B0']['status'] for ss,k,p in D if ss==s and p=='B3' and D[ss,k,p]['reason_code']=='TECHNICAL_FAILURE'))
        print('technical split',s,m['slices'][s]['technical_by_B0_route'])
    for s in ['photos','stress']:
        groups=defaultdict(list)
        for k,r in refs[s].items():
            groups['expected_'+r['expected_action']].append(k)
            if s=='stress':
                groups[r['case_type']].append(k)
                groups[r['variant']].append(k)
                if r['variant']=='conflict': groups[r['metadata']['conflict_subtype']].append(k)
            else: groups[r['view']].append(k)
        m['slices'][s]={group:{p:getcounts(s,ids,p) for p in pols} for group,ids in groups.items()}
        print(s,{g:sc['B3']['primary_reasons'] for g,sc in m['slices'][s].items()})
    m['source_cost']={'batch_size':fm['batch_size'],'actual_shared_page_passes_reported':fm['total_raw_calls'],'counterfactual_standalone_page_passes':{p:sum(m['suites'][s][p]['source_cost']['standalone_page_passes'] for s in suite_n) for p in pols},'missing_information':'Actual GPU generate invocations, fallback overhead and true standalone request latency not in public records'}
    m['audit_summary_check']={'source':audit,'upper_recalculated':upper_error_95(audit['W'],audit['A']),'counts_reconcile':audit['N']==audit['A']+audit['R']+audit['U'] and audit['A']==audit['W']+audit['C'],'technical_failures':None,'human_followup':(audit['R']+audit['U'])/audit['N'],'correct_yield':audit['C']/audit['N'],'silent_errors_per_100':100*audit['W']/audit['N'],'case_level_status':'not checked, no local audit trace','zero_error_min_accepted_below_one_percent':next(i for i in range(1,501) if upper_error_95(0,i)<0.01)}
    print('audit',m['audit_summary_check']['upper_recalculated'])
    # Compare layout structure using only manifest IDs and rendering rules. No new audit pages.
    split={s:load(cfg['manifests'][s]) for s in ['fit','threshold','compare','audit']}
    sigs=defaultdict(list)
    for s,manifest in split.items():
        for lid in manifest['layouts']:
            t=_theme_for_layout(lid)
            sigs[(t.font_family,t.summary_position,t.border_style,t.accent_rgb,t.header_bg_rgb)].append(lid)
    m['manifest_structure']={'unique_case_ids':len({c['case_id'] for v in split.values() for c in v['cases']}),'unique_base_ids':len({c['base_id'] for v in split.values() for c in v['cases']}),'unique_layout_ids':sum(len(v) for v in sigs.values()),'render_theme_count':len(sigs),'shared_themes':[v for v in sigs.values() if len(v)>1],'structural_variation':'one renderer, fixed page and row grammar','split_capture_mapping':'case type and capture effect both indexed modulo five','audit_count_by_variant':dict(Counter(c['variant'] for c in split['audit']['cases']))}
    print('structure',m['manifest_structure'])
    # Only replay existing pilot development strings. No tuning, scoring of new test policies or new model calls.
    demo=load('results/t01_t05_real/t01_t04_t05_live.json')
    m['pilot']={'archived_selection':[pilot['selected_direct_format'],pilot['selected_rows_format']],'frozen_selection':[cfg['pilot']['selected_direct_format'],cfg['pilot']['selected_rows_format']],'archived_correct':sum(r['b3_correct'] for r in pilot['b3_dev_diagnostic']),'live_demo_status':{k:v['B3']['status'] for k,v in demo.items()}}
    direct={r['case_id']:r['raw_output'] for r in pilot['direct_results']['json']}
    rows={r['case_id']:r['raw_output'] for r in pilot['rows_results']['json']}
    dev={r.case_id:vars(r) for r in generate_dev_and_pilot_specs() if r.case_id in direct}
    replay=[];times=[];pilot_cases={}
    for k in direct:
        t=time.perf_counter()
        dec=decide('invoice_payable',parse_direct_response(direct[k],'invoice_payable',fmt='json'),parse_rows_response(rows[k],fmt='json'),'B3').to_public_dict()
        times.append(time.perf_counter()-t)
        cost['cached_trace_reuses']+=2
        replay.append({'case_id':k,'decision':dec,'reference':dev[k]})
        pilot_cases[k]={'status':dec['status'],'reason':dec['reason_code'],'correct':is_decision_correct(dec,dev[k])[0]}
    prov['actual_counts']['pilot_cached_pairs']=len(replay)
    cost['stage_wall_sec']['Verifier']={'p50':float(np.median(times)),'p95':float(np.percentile(times,95)),'mean':float(np.mean(times)),'total':sum(times),'scope':'dev pilot parse and verify only'}
    cost['accounting']='Zero live generation. Replayed 10 archived synthetic dev Patram A+B response pairs with current parser and verifier. All final results inspected as saved decisions. No audit replay.'
    sc=score_policy_records(replay)
    m['pilot']['cached_json_json_replay']={'correct_outcomes':sum(r['correct'] for r in pilot_cases.values()),'cases':pilot_cases,'summary':{k:v for k,v in sc.items() if not k.startswith(('latency','standalone'))}}
    print('pilot',m['pilot'])
    return 0

if __name__=='__main__': sys.exit(main())
