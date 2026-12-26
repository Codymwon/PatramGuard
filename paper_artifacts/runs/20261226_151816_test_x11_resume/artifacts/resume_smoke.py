"""CPU fixture fault injection. Run from the extracted project root."""
from pathlib import Path
from unittest.mock import patch
import json
import sys

sys.path.insert(0, str(Path.cwd()))
from patramguard.archive import RunArchiver, sha256_file
from patramguard.expansion.settings import configure, settings, DEFAULT
from patramguard.expansion import runner
from patramguard.expand import main

with RunArchiver(stage="test",tag="x11_resume",reader="fixture") as archive:
    configure(archive, DEFAULT, settings())
    archive.copy_into_artifacts(Path(__file__))
    dest = Path("work") / archive.run_id
    dest.mkdir(exist_ok=False)
    args = ["run","--dataset","cards","--reader","fixture"]
    original = runner.save_checkpoint
    completed = []
    def partial(run,data):
        original(run,data)
        completed.append(run.run_id)
        if len(completed) == 3:
            raise KeyboardInterrupt("Deliberate fixture interruption after three predictions")
    with patch.object(runner,"save_checkpoint",partial):
        try:
            main(args + ["--fresh","--out",str(dest/"interrupted")])
        except KeyboardInterrupt:
            pass
        else:
            raise AssertionError("Interruption did not fire")
    assert len(completed)==3
    private = Path("local_traces")/completed[0]
    hashes = {p:sha256_file(p) for p in private.rglob("*") if p.is_file()}
    pack = ["--pack",str(private/"pack")]
    assert main(args + pack + ["--resume",str(private),"--out",str(dest/"continued")]) == 0
    assert all(sha256_file(p)==h for p,h in hashes.items())
    assert main(args + pack + ["--fresh","--out",str(dest/"reference")]) == 0
    def read(tag):
        p = dest/tag
        design = json.loads((p/"result.json").read_text())
        assert design["resumed"] == (tag == "continued")
        raw = (Path("local_traces")/design["run_id"]/"raw_responses.jsonl").read_text()
        rows = [json.loads(line) for line in (p/"decisions.jsonl").read_text().splitlines()]
        return {(r["id"],r["policy"]):(r["status"],r["answer_digest"],r["reason"]) for r in rows}, len(raw.splitlines())
    a,x = read("continued")
    b,y = read("reference")
    assert len(a) == 56 and a==b and (x,y)==(15,24)
    assert main(["compare","--run",str(dest/"continued"),"--baseline",str(dest/"reference")])==2
    archive.model_info.update(expected_cases=8,actual_cases=8)
    archive.finalize(metrics=dict(reader="fixture",matched=len(a),resumed_reads=x,reference_reads=y,
        checkpoint_preserved=True,interrupted_id=completed[0],excluded_from_reproduction=True),
        note="Injected fixture interruption. Three reused predictions. Independent comparison refused as required.",
        log_milestone=True)
    print(archive.run_id)
