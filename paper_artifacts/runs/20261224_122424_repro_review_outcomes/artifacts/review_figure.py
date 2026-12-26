"""Render the six frozen suites from the post-hoc reconciliation archive. No model execution."""
from pathlib import Path
import sys, io, os, contextlib, traceback, shlex, json
sys.path.insert(0,str(Path.cwd()))
from patramguard.archive import RunArchiver,sha256_file,save_dual_figure
src=Path("paper_artifacts/runs/20261224_122201_repro_review_saved_decisions")
a=RunArchiver(stage='repro',tag='review_outcomes',reader='patram',scientific_status='exploratory_post_hoc',command=shlex.join(['uv','--cache-dir','.uv-cache','run','--no-sync','python',sys.argv[0]]))
log=io.StringIO()
m={'reader':'patram','scientific_status':'exploratory_post_hoc','source':src.name}
cfg={}; model={};policies={};cost={};rc=1
with contextlib.redirect_stdout(log),contextlib.redirect_stderr(log):
    try:
        a.copy_into_artifacts(Path(__file__),'review_figure.py')
        meta=json.loads((src/'run_meta.json').read_text())
        data=json.loads((src/'metrics.json').read_text())
        cfg=meta['code_provenance']['config']
        cfg['script_sha256']=sha256_file(Path(__file__))
        policies=meta['code_provenance']['policies']
        model=meta['model_data_provenance']
        model['source_metrics_hash']=sha256_file(src/'metrics.json')
        model['expected_counts']={'points':30,'request_policy_pairs':3240}
        cost=meta['cost_latency']
        cost.update(accounting='Plot only from aggregate archived Patram counts. No inference, replay, or additional verifier calls.',saved_decisions_examined=0,cached_trace_reuses=0)
        cost['stage_wall_sec']['Verifier']=cost['stage_wall_sec']['Pass A'].copy()
        os.environ.setdefault('MPLCONFIGDIR',str(a.local_trace_dir/'mpl-cache'))
        import matplotlib as mpl
        mpl.use('Agg')
        import matplotlib.pyplot as plt
        from matplotlib.patches import Rectangle
        from PIL import Image
        mpl.rcParams.update({'font.family':'DejaVu Sans','pdf.fonttype':42,'font.size':9,'text.color':'#152738'})
        fig=plt.figure(figsize=(13.3,8.5),facecolor='white')
        ink='#152738'; muted='#4e6373'; colors=['#087E83','#CE482F','#AEBECD','#F2C25F']
        fig.text(.025,.948,'Which approvals did verification withhold?',size=21,weight='bold')
        fig.text(.026,.908,'Each bar covers all requests in one suite. The numbers at right count decisions. Accuracy is the share of accepted answers scored correct.',size=10.7,color=muted)
        for xx,col,desc in zip([.026,.245,.537,.689],colors,['Correct approval (C)','Wrong or unsupported approval (W)','Review (R)','Abstention (U)']):
            fig.add_artist(Rectangle((xx,.86),.014,.019,transform=fig.transFigure,facecolor=col,edgecolor='none'))
            fig.text(xx+.021,.862,desc,size=9.8)
        suites=[('invoices','Clean invoices','100 Hyperbots pages'),('invoices_blur','Blurred invoices','the same 100 pages'),('stress','Stress tests','240 views of 40 bills'),('photos','Phone photos','28 views of 14 sheets'),('roles','Label swaps','80 pages in 40 pairs'),('receipts','Receipts','100 SROIE scans')]
        rows=[]
        for j,(key,title,scope) in enumerate(suites):
            left=.025+.49*(j%2); top=.826-.243*(j//2)
            ax=fig.add_axes([left,top-.216,.46,.216])
            ax.set_xlim(0,1);ax.set_ylim(0,1);ax.axis('off')
            ax.plot([0,1],[.996,.996],lw=.9,color='#708391')
            ax.text(0,.882,title,fontsize=12.3,fontweight='bold')
            ax.text(.996,.887,scope,fontsize=9.4,ha='right',color=muted)
            xx=[.61,.688,.765,.84,.995]
            for x,desc in zip(xx,['C','W','R','U','Acc.']):
                ax.text(x,.737,desc,ha='right',fontsize=9,color=muted,weight='bold')
            ax.text(.074,.737,'Share of requests',fontsize=9,color=muted)
            for i,pol in enumerate(['B0','B1','B2','B3','B4']):
                v=data['suites'][key][pol]['strict']
                rows.append({'reader':'patram','suite':key,'policy':pol,'source':model['source_runs']['final'],'title':title,'scope':scope,**v})
                assert sum(v[k] for k in 'CWRU')==v['N']
                y=.638-.134*i
                if pol=='B3': ax.add_patch(Rectangle((-.009,y-.066),1.017,.132,clip_on=False,color='#E4F4F2',lw=0))
                weight='bold' if pol=='B3' else 'normal'
                ax.text(0,y,pol,va='center',weight=weight,size=9.4)
                l=.074
                for k,col in zip('CWRU',colors):
                    w=.448*v[k]/v['N']
                    ax.add_patch(Rectangle((l,y-.0405),w,.081,lw=0,facecolor=col))
                    l+=w
                for x,n in zip(xx,[v[k] for k in 'CWRU']+[f"{100*v['accepted_accuracy']:.1f}%" if v['A'] else 'N/A']):
                    ax.text(x,y,str(n),ha='right',va='center',fontsize=9.4,weight=weight)
        fig.text(.025,.078,'B0  Direct read       B1  Amount agreement       B2  Field agreement       B3  Full verification       B4  Equation required',fontsize=10.1,weight='bold')
        fig.text(.025,.045,'Invoice scoring requires the correct amount and role. Receipts use the amount alone. Reviews include technical failures. The separate synthetic audit is excluded.',fontsize=9.2,color=muted)
        fig.text(.025,.018,'PatramGuard   /   Patram 1.5-7B   /   Frozen benchmark 20261224_105317_benchmark_all   /   Post-hoc presentation',fontsize=8.1,color=muted)
        model['actual_counts']={'points':len(rows),'request_policy_pairs':sum(r['N'] for r in rows)}
        assert model['actual_counts']==model['expected_counts']
        base=a.artifacts_dir/'policy_outcomes'
        save_dual_figure(fig,base,csv_rows=rows,dpi=300)
        plt.close(fig)
        with Image.open(base.with_suffix('.png')) as im:
            im.load()
            assert abs(im.info['dpi'][0]-300)<.05
            print('PNG',im.size,im.info['dpi'])
            im.thumbnail((1320,900))
            im.save(a.local_trace_dir/'thumbnail.png')
        assert base.with_suffix('.pdf').read_bytes().startswith(b'%PDF')
        print('Rendered 30 policy/suite rows as PNG, vector PDF and CSV.')
        m.update(suites=data['suites'],policy_hash=data['policy_hash'],source_cost=data['source_cost'],interpretation=data['interpretation'],paired_diagnostics=data['comparisons'])
        rc=0
    except Exception as exc:
        m['failure_reason']=type(exc).__name__
        traceback.print_exc()
a.finalize(exit_code=rc,run_status='complete' if rc==0 else 'failed',metrics=m,console_log=log.getvalue(),config_info=cfg,model_info=model,cost_latency=cost,policies=policies,note='Six-suite post-hoc outcome breakdown from archived Patram counts. No new inference.' if not rc else 'Figure rendering failed. See console.log.',log_milestone=True)
print(a.run_id,log.getvalue())
sys.exit(rc)
