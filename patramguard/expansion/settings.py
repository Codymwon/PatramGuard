import json
from pathlib import Path
from . import VERSION, REVISION, SEED
from patramguard.archive import sha256_file, sha256_json
from patramguard.integrity import reader_config
from patramguard.tasks import TASKS

DEFAULT = Path("config/expansion/default.json")


def settings(path=DEFAULT):
    config = json.loads(DEFAULT.read_text())
    if path != DEFAULT:
        cfg = json.loads(path.read_text())
        if set(cfg) - {"version", "dataset", "policies", "financial", "task", "lang"}:
            raise ValueError("Unknown profile settings")
        config.update(cfg)
    if (
        config["version"] != VERSION
        or config["seed"] != SEED
        or reader_config(config).revision != REVISION
        or config["bootstrap"] != 2000
    ):
        raise ValueError("Profile version, seed or pin mismatch")
    return config


def configure(run, path, config):
    run.configure(path, config)
    run.policies.update(
        {k: config[k] for k in ("policies", "financial", "unavailable")}
    )
    run.config_info.update(
        expansion=VERSION,
        task_versions={k: t.version for k, t in TASKS.items()},
        effective_sha256=sha256_json(config),
    )
    run.model_info.update(blur_radius=8, expected_cases=None, actual_cases=0)
    run.write_artifact_json(
        "expansion_settings.json", dict(reader=run.reader, **config)
    )


def policy_hash(config, policies, batch):
    from patramguard.prompts import all_prompt_hashes

    base = Path(__file__).resolve().parents[1]
    return sha256_json(
        [
            config,
            policies,
            batch,
            all_prompt_hashes(),
            {
                str(p.relative_to(base)): sha256_file(p)
                for p in sorted(base.rglob("*"))
                if p.suffix in (".py", ".ttf")
            },
        ]
    )
