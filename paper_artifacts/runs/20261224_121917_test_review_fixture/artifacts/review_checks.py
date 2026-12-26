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
if __name__=='__main__': sys.exit(main())
