"""Package the X1.1.0 working-tree deliverables without any raw/private archives."""
from pathlib import Path
import csv, json, sys, zipfile, shutil, re
from collections import Counter

sys.path.insert(0, str(Path.cwd()))
from patramguard.archive import RunArchiver, sha256_file
from patramguard.expansion.settings import configure, settings, DEFAULT
from patramguard.expansion.reporting import read_run

P=Path
journal=P("paper_artifacts")
runs=journal/"runs"
prefix='20261226_'
base=P("work/expansion-development")
def load(p):
    return json.loads(p.read_text())
def prior(path):
    return {str(P(n)):h for h,n in (line.split("  ",1) for line in path.read_text().splitlines())}
def csvfile(path,head,items):
    with path.open("x",newline="") as f:
        w=csv.writer(f)
        w.writerow(head)
        w.writerows(items)
def members(roots):
    for name,p in roots.items():
        if p.is_file():
            yield name,p
        else:
            for f in sorted(p.rglob("*")):
                if f.is_file():
                    yield name+"/"+str(f.relative_to(p)),f
def bundle(path,roots):
    items=list(members(roots))
    assert len(items)==len({name for name,f in items})
    with zipfile.ZipFile(path,"x") as z:
        for name,f in items:
            assert not f.is_symlink() and "local_traces" not in f.parts and "data/private" not in str(f)
            info=zipfile.ZipInfo(name)
            info.external_attr=0o100644 << 16
            z.writestr(info,f.read_bytes(),zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None
        for name,f in items:
            assert z.read(name)==f.read_bytes()
    return len(items)

with RunArchiver(stage="repro",tag="x11_delivery",reader="fixture") as run:
    configure(run,DEFAULT,settings())
    run.copy_into_artifacts(P(__file__))
    out=P("work") / run.run_id
    out.mkdir(exist_ok=False)
    print(out,flush=True)
    jobdirs=sorted(d for d in runs.iterdir() if d.name>=prefix+'102224' and d.name!=run.run_id and d.is_dir())
    mapping={d.name[9:15]:d for d in jobdirs}
    def output(t):
        return P("results/expansion/X1.1.0")/mapping[t].name
    def results(t):
        return load(mapping[t]/"metrics.json")
    initial=prior(base/"tree.sha256")
    frozen=prior(base/"original.sha256")
    assert len(frozen)==355 and all(sha256_file(P(k))==v for k,v in frozen.items())
    for d in jobdirs:
        m=load(d/"run_meta.json")
        assert all(sha256_file(d/f["path"])==f["sha256"] for f in m["output_manifest"])
    clean=results('151645')
    assert clean["identical_rebuild"] and clean["tests"]["passed"]==results('151523')["pytest"]["passed"]==166
    assert clean["preserved_files"]==len(frozen)
    release=P("work") / mapping["151639"].name / "PatramGuard.zip"
    assert sha256_file(release)==clean["zip_sha256"]
    entries=load(release.with_suffix("")/"SOURCE_SHA256.json")
    for name,digest in entries.items():
        if name!="config/dev.json": assert sha256_file(P(name))==digest, name
    packs={k:P("work")/("x11-"+k)/"pack" for k in ("development","reserved")}
    manifests={}
    for key,t in zip(packs,["150018","150103"]):
        directory=packs[key]
        dataset=load(directory/"manifest.json")
        assert dataset["reader"]=="fixture" and dataset["version"]=="X1.1.0"
        assert all(g["kind"]=="synthetic" for g in load(directory/"references.json").values())
        assert all(sha256_file(directory/path)==h for path,h in dataset["files"].items())
        digest=sha256_file(directory/"manifest.json")
        assert digest==load(mapping[t]/"artifacts/pack_seal.json")["sha256"]
        manifests[key]=digest
    assert results("151734")["keys"]==8283 and results("151734")["exact_reproduction"]
    for t in ("151516","151624"):
        design, rows, meta=read_run(output(t))
        assert len(rows)==8283 and design["reader"]=="fixture"
        assert all(m["C"]+m["W"]+m["R"]+m["U"]==m["N"] for m in results(t)["groups"])
    assert results("151635")["source"]==mapping["151516"].name
    rec=next(m for m in results("151516")["groups"] if (m["dataset"],m["task"],m["policy"])==("financial","invoice_payable","recovery"))
    assert (rec["answerable"],rec["answerable_accepted"],rec["W"])==(30,28,0)
    from PIL import Image
    for item in design["policies"]:
        f=output("151635") / item
        with Image.open(f.with_suffix(".png")) as im:
            assert round(im.info["dpi"][0])==300
        assert f.with_suffix(".pdf").read_bytes().startswith(b"%PDF-")
        assert "reader" in f.with_suffix(".csv").read_text().splitlines()[0]
    print("Archived manifests and all figure triplets checked.")
    docs=bundle(out/"Fictional_documents.zip",packs)
    shutil.copyfile(release,out/"PatramGuard-source.zip")
    shutil.copyfile(base/"resume_smoke.py",out/"resume_smoke.py")
    shutil.copyfile(mapping["151645"]/"artifacts/clean_test.json",out/"offline_tests.json")
    claim={"reader":"fixture","live_model_calls":0,"independent_fixture_runs":[mapping[t].name for t in ["151516","151624"]],
           "comparison":results("151734"),"scripted_requests":607,"groups":286,
           "input_manifests":manifests,"preserved_files":len(frozen),"source_files":len(entries),
           "source_zip_sha256":sha256_file(release),"rebuild_identical":True,"figure_triplets":len(design["policies"]),
           "interruption":results("151816"),"regression":{k:v for k,v in clean["tests"].items() if k!="cases"}}
    (out/"verification.json").write_text(json.dumps(claim,indent=2)+"\n")
    def cmd(d):
        command=(d/"command.txt").read_text().strip()
        if 'scripts/test_offline.py' in command or 'patramguard.expand' in command or 'scripts/build_release.py' in command or 'verify_expansion_release' in command or 'resume_smoke' in command or 'delivery.py' in command:
            return re.sub(r"^'[^']*/\.venv/bin/python'", "uv run --no-sync python", command)
        return 'Child process of scripts/test_offline.py'
    commands=[]
    for d in jobdirs:
        m=load(d/"run_meta.json")
        commands.append([m["reader"],d.name,m["run_status"],m["exit_code"],cmd(d)])
    csvfile(out/"commands.csv",["reader","run_id","status","exit_code","command"],commands)
    changed=[]
    for name in sorted(set(initial)|set(entries)):
        file=P(name)
        if not file.is_file() or name.startswith("build/"):continue
        if name not in initial:changed.append(("added",name))
        elif sha256_file(file)!=initial[name]: changed.append(("modified",name))
    assert all(k not in frozen for _,k in changed)
    files=[(status,name) for status,name in changed]
    files.extend(("delivery",str(out/name)) for name in ["DELIVERY.md","commands.csv","workspace_files.csv","verification.json","SHA256SUMS","Fictional_documents.zip","PatramGuard-source.zip","Fixture_reports.zip","offline_tests.json","resume_smoke.py"])
    files.extend(("delivery archive",str(run.run_dir/name)) for name in ["command.txt","console.log","git_diff.patch","metrics.json","run_meta.json","artifacts/DELIVERY.md","artifacts/SHA256SUMS","artifacts/commands.csv","artifacts/delivery.py","artifacts/verification.json"])
    
    generated=[*jobdirs,*(P('local_traces')/p.name for p in jobdirs),
               P("work")/mapping["151639"].name, P("work")/mapping["151816"].name,
               P("work")/mapping["151645"].name, P("results/expansion/X1.1.0"),
               *[P('work')/k for k in ('x11-development','x11-reserved','x11-validation')],
               base]
    generated.extend(P("work")/d.name for d in jobdirs if d.name.endswith("_x11_delivery"))
    for path in generated:
        private=path.parts[0]=="local_traces"
        files.extend((("local only" if private else "generated"),str(p)) for p in sorted(path.rglob("*")) if p.is_file() and not any(k in p.parts for k in ("__pycache__",".venv",".uv-cache")))
    csvfile(out/"workspace_files.csv",["change","path"],files)
    print("Changes", changed)
    notes=["# X1.1.0 delivery · 26 December 2026",
        "**Reader = fixture.** All counts below describe scripted development software. No live Patram reads, external dataset scores, human validation, real camera observations or production claims.",
        "## Delivered files",
        "- [Source ZIP](PatramGuard-source.zip) with 125 source and asset files plus an internal SHA-256 list. The offline install, installed-package font probe, 166 tests and deterministic rebuild passed. The external digest is in [verification.json](verification.json).\n- [Fictional documents](Fictional_documents.zip) contains two separately sealed packs. Only development is eligible to run. Print the pilot's first page after language review. The 100-card study stays reserved. No photos are included.\n- [Fixture results](Fixture_reports.zip) includes all decisions from two fresh runs, paired analyses, costs, failure tables, 21 chart triplets and a LaTeX file.\n- [Task matrix and research manual](../../docs/X1.md) · [14-source register](../../docs/SOURCES.md) · [Checklist](../../docs/EXPANSION_CHECKLIST.md) · [Tests](offline_tests.json) · [Archive commands](commands.csv) · [Workspace inventory](workspace_files.csv).",
        "## What passed",
        "The clean source rebuild matched SHA-256 `"+sha256_file(release)+"`. Every one of the 355 historical files recorded at the start matched. That check compared bytes. There was no historical benchmark rerun or reopening of the audit. Tests passed in the checkout and the isolated installation, with 110 existing and 56 additional cases. All 8,283 decisions on 607 requests matched across two fresh fixture runs. Their scope is 21 tasks and 286 task, language, dataset and policy groups. The fixture parity test passed for eight cards at batch two. In a separate interruption test, three checkpointed predictions were reused. All 56 card decisions matched a fresh reference and the resumed run was rejected as an independent replicate.",
        "The four clear DOB approvals, two reviews and two abstentions matched the pilot key. In the 46 paired payable examples, the direct fixture approved 28 correct and eight unsafe, with ten abstentions. X1 B3 approved 26 correct and none unsafe, referred 16 and abstained on four. Recovery accepted two additional correct answers from scripted margin reads. It still withheld two of the 30 answerable cases. These workloads come from designed failure cases. The independent live reader, recovery benefit, schema constraints, risk fitting, GPU costs, print quality, language and photos all require further evidence. No module was promoted.",
        "## How to reproduce",
        "Extract the source into a new directory and use the Python 3.11 installation commands in README.md. Follow docs/X1.md for the complete clean-room sequence and GPU instructions. All paths below are relative to the source root. Paths already used must be replaced with fresh ones. The CSV retains the original invocations, including failed drafts, unavailable gates and expected test rejections. Old versions are historical records. Do not mix their seals or outputs with X1.1.0.",
        "The exact substantive X1.1.0 commands from this checkout follow. After each run use its printed output path in subsequent commands. The installation check's optional second argument is a private pre-work digest list, which can be omitted outside the checkout. The archive verifier requires the CPU wheels and build tools cached in .uv-cache. The resume smoke test can be copied from this delivery directory into work/expansion-development/."]
    tags=["150018","150103","150111","150939","150940","150954","151516","151624","151635","151734","151523","151639","151645","151816"]
    notes+=["```bash\n"+"\n".join("# "+mapping[k].name+"\n"+cmd(mapping[k]) for k in tags)+"\n```",
       "Use these independently recorded SHA-256 seals for the two delivered packs if their creation archive is absent.\n\n"+'\n'.join("- "+k+" · `"+v+"`" for k,v in manifests.items()),
       "## Source and documentation changes",
       "These paths are relative to the original working tree, which already had uncommitted work. The file inventory also lists generated outputs and private trace paths, without copying any private contents. The two append-only logs, this delivery folder and the delivery run itself continue to grow through finalization. Interpreter caches and environment files are excluded."]
    notes += ["### "+op.title()+"\n\n"+"\n".join("- `"+k+"`" for label,k in changed if label==op) for op in ("added","modified")]
    (out/"DELIVERY.md").write_text("\n\n".join(notes)+"\n")
    reports=bundle(out/"Fixture_reports.zip",{"first":output("151516"),"second":output("151624"),
        "report":output("151635"),"compare":output("151734"),"parity":output("150940"),
        "inspection":output("150939"),"verification.json":out/"verification.json",
        "resume_smoke.py":out/"resume_smoke.py","commands.csv":out/"commands.csv",
        "X1.md":P("docs/X1.md"),"SOURCES.md":P("docs/SOURCES.md"),
        "EXPANSION_CHECKLIST.md":P("docs/EXPANSION_CHECKLIST.md")})
    hashes={p.name:sha256_file(p) for p in sorted(out.iterdir())}
    (out/"SHA256SUMS").write_text(''.join(f"{digest}  {name}\n" for name,digest in hashes.items()))
    for name in ("SHA256SUMS","commands.csv","verification.json","DELIVERY.md"):
        run.copy_into_artifacts(out/name)
    run.model_info.update(expected_cases=355,actual_cases=355,manifest_hashes=manifests)
    run.finalize(metrics={**claim,"archives":len(jobdirs),"artifacts":hashes,"document_files":docs,
                          "report_files":reports,"files_changed":dict(Counter(k for k,v in changed))},
                log_milestone=True,note="Fixture delivery checked against run manifests, release and original file digests.")
    print("Delivered",out)
