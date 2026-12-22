"""Small supervised nearest-neighbor classifier for unfamiliar invoice labels."""
import math
import re
from collections import Counter

LABELS = {
    "vendor": ["supplier legal name", "seller name", "billed by", "merchant", "vendor company", "supplier business"],
    "invoice": ["document identifier", "invoice reference", "bill number", "billing reference", "invoice code", "document number"],
    "date": ["issued on", "issue date", "billing date", "document date", "date of issue"],
    "po": ["order reference", "procurement reference", "buyer order number", "purchase reference", "order identifier"],
    "currency": ["payment currency", "billing currency", "currency code"],
    "billing": ["invoice type", "payment type", "billing mode"],
    "subtotal": ["net value", "amount before tax", "net total", "pre tax amount"],
    "tax": ["tax amount", "vat amount", "gst amount", "total tax"],
    "total": ["payable amount", "balance payable", "final amount", "amount payable", "gross total", "total payable"],
}


def features(label):
    normalized = " " + re.sub(r"[^a-z0-9]+", " ", label.casefold()).strip() + " "
    return Counter(normalized[i:i+n] for n in (2, 3) for i in range(len(normalized)-n+1))


def similarity(left, right):
    numerator = sum(value * right.get(key, 0) for key, value in left.items())
    denominator = math.sqrt(sum(v*v for v in left.values()) * sum(v*v for v in right.values()))
    return numerator / denominator if denominator else 0


TRAINING = [(field, features(label)) for field, labels in LABELS.items() for label in labels]


def candidates(text):
    """Return source-backed candidates and label similarity, never invented values."""
    for line in text.splitlines():
        match = re.match(r"^\s*([^:#]{2,60})\s*[:#]\s*(\S.*)$", line)
        if not match:
            continue
        label, value = match.groups()
        vector = features(label)
        scores = {}
        for field, example in TRAINING:
            scores[field] = max(scores.get(field, 0), similarity(vector, example))
        ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
        field, score = ranked[0]
        if score >= .74 and score - ranked[1][1] >= .12:
            yield field, value.strip(), round(score, 3), line.strip()
