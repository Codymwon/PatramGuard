"""Native-scale diagnostics. Never combine them with task approval counts."""

import re
from unicodedata import normalize


def distance(a, b):
    if len(a) < len(b):
        a, b = b, a
    costs = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev = costs
        costs = [i]
        for j, y in enumerate(b, 1):
            costs.append(min(prev[j] + 1, costs[j - 1] + 1, prev[j - 1] + (x != y)))
    return costs[-1]


def sarvam_text(s):
    # Default scoring normalization in sarvamai/indic-ocr-bench metrics.py, Apache 2.0.
    punctuation = r"!-/:-@\[-`{-~\u0964\u0965\u0e4f\u2013-\u2015\u2018-\u201f\u2026\u2030-\u203e\u20a0-\u20cf\u2100-\u214f\u2190-\u21ff\u2300-\u23ff\u25a0-\u25ff\u2600-\u26ff\u2700-\u27bf"
    s = normalize("NFC", normalize("NFKC", s))
    s = re.sub(r"\s+([" + punctuation + r"])", r"\1", s)
    return " ".join(re.sub("[\u200b-\u200d\ufeff]", "", s).split())


def ocr_scores(reference, hypothesis, numbers):
    a, b = map(sarvam_text, (reference, hypothesis))

    def rate(x, y):
        return min(1.0, distance(x, y) / len(x)) if x else float(bool(y))

    observed = re.findall(r"[+−-]?\d+(?:[.,]\d+)*", b)
    return dict(
        cer=rate(a, b),
        wer=rate(a.split(), b.split()),
        characters=len(a),
        words=len(a.split()),
        labelled_numbers=len(numbers),
        exact_numbers=sum(x == y for x, y in zip(numbers, observed)),
        digit_sequence_correct=int(re.findall(r"\d", a) == re.findall(r"\d", b)),
        decimal_punctuation_correct=int(
            re.findall(r"(?<=\d)[.,](?=\d)", a) == re.findall(r"(?<=\d)[.,](?=\d)", b)
        ),
        negation_correct=int(re.findall("[−-]", a) == re.findall("[−-]", b)),
    )


def mcq_accuracy(pairs):
    if any(k not in tuple("ABCD") for _, k in pairs):
        raise ValueError("Unknown answer key")
    return sum(a == k for a, k in pairs) / len(pairs) if pairs else None


def span_scores(prediction, references):
    from collections import Counter

    if not references:
        raise ValueError("QA answerability requires review")

    def score(ref):
        x, y = ref.split(), prediction.split()
        return 2 * sum((Counter(x) & Counter(y)).values()) / max(1, len(x) + len(y))

    return dict(exact=prediction in references, token_f1=max(map(score, references)))
