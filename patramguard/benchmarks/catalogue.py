"""Publisher metadata snapshot. A pinned repository does not grant rights."""

HF = "https://huggingface.co/datasets/"
GH = "https://github.com/"
# title, upstream, data revision, licence or access condition, local adapter gate, native target
SOURCES = {
    "patrambench": (
        "PatramBench",
        "https://bharatgen.com/datasets/",
        None,
        "Unreleased",
        "NO_PUBLIC_RELEASE",
        "unknown",
    ),
    "bhasha": (
        "BhashaBench-Multi",
        HF + "bharatgenai/BhashaBench-Multi",
        "b40267fcfff8656281b78b8eaf995757a66de256",
        "CC BY 4.0",
        None,
        "MCQ accuracy",
    ),
    "indicparam": (
        "IndicParam",
        HF + "bharatgenai/IndicParam",
        "11e7747f5341e68b93563560dec4c3696ffc5f42",
        "CC BY-NC 4.0",
        "NONCOMMERCIAL_PERMISSION_REQUIRED",
        "MCQ accuracy",
    ),
    "parambench": (
        "ParamBench",
        HF + "bharatgenai/ParamBench",
        "8bc79a67cfb46b9b0c6dbf6eabd812388d7b5f65",
        "Non-commercial research and evaluation",
        "NONCOMMERCIAL_PERMISSION_REQUIRED",
        "MCQ accuracy",
    ),
    "sarvam": (
        "Sarvam Indic OCR Bench",
        HF + "sarvamai/indic-ocr-bench",
        "84ce7ce447456a92bcbf25f3c0a55d6a5a44a24b",
        "Apache 2.0",
        None,
        "CER / WER",
    ),
    "indicgov": (
        "IndicGovBench-Doc",
        HF + "Orgpedia/indicGovBench-Doc",
        "802b29f5b9948a58ef616b81ff62d4700142187d",
        "CC BY 4.0",
        None,
        "Provider structure scorer",
    ),
    "indicdlp": (
        "IndicDLP",
        HF + "ai4bharat/indicdlp",
        "7f23f6d8569dd6336534dd9700259b9843ecab5e",
        "MIT, gated",
        "ACCESS_AGREEMENT_REQUIRED",
        "COCO layout",
    ),
    "nayana": (
        "NayanaOCRBench Natural",
        HF + "Cognitive-Lab/NayanaOCRBench_Natural",
        "2684870ad1a0ba271ed56c31e19cb05a6b78c291",
        "CC BY-NC 4.0",
        "NONCOMMERCIAL_PERMISSION_REQUIRED",
        "Page OCR",
    ),
    "indicqa": (
        "IndicQA",
        HF + "ai4bharat/IndicQA",
        "d7e91454f5c8a85b82e2549453521a2b7a185c44",
        "CC BY 4.0",
        None,
        "Extractive QA",
    ),
    "docile": (
        "DocILE",
        "https://docile.rossum.ai/",
        None,
        "Research request and token",
        "TOKEN_REQUIRED",
        "KILE / LIR",
    ),
    "funsd": (
        "FUNSD",
        "https://guillaumejaume.github.io/FUNSD/work/",
        None,
        "Non-commercial research and education",
        "TERMS_AND_IMAGE_RIGHTS_REQUIRED",
        "Field links",
    ),
    "pubtables": (
        "PubTables-1M",
        HF + "bsmock/pubtables-1m",
        "35b1c097807e0b07ec5313879b85956b7b3890db",
        "CDLA-Permissive-2.0",
        None,
        "GriTS",
    ),
    "dude": (
        "DUDE",
        GH + "duchallenge-team/dude",
        None,
        "RRC registration",
        "REGISTRATION_REQUIRED",
        "Document QA",
    ),
    "vrd": (
        "VRD-UQA",
        GH + "DavideNapolitano/VRD-UQA",
        None,
        "CC BY-NC 4.0 project, upstream terms apply",
        "DUDE_AND_MPDOCVQA_RIGHTS_REQUIRED",
        "Answerability",
    ),
}
CODE = {
    "docile": "45f1f00d184664e23b0fb657574ce07b2bfac065",
    "dude": "bad1cb13d87a6cde5d3b8815f370fb82567cfacf",
    "vrd": "b3ed75dd8fb38fc3c5dfbbb9fa55ecddaac0bdb9",
    "indicgov": "bcd4ecdadff50aced99f4dfa3ab6fd821b41f877",
    "pubtables": "16d124f616109746b7785f03085100f1f6247575",
}


def catalogue(source=None):
    if source and source not in SOURCES:
        raise ValueError("Unknown source")
    return {
        k: dict(
            title=title,
            url=url,
            revision=revision,
            tooling_commit=CODE.get(k),
            license=license,
            enabled=False,
            reason=gate or "REVIEWED_LOCAL_INTAKE_REQUIRED",
            native_target=target,
            sample_schema_checked=gate is None,
            checked="2026-12-26",
            evaluation=False,
            adaptation=False,
            redistribution=False,
        )
        for k, (title, url, revision, license, gate, target) in SOURCES.items()
        if not source or source == k
    }
