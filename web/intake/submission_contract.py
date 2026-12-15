"""提交契约: the single source for what a submission may contain.

Python validators import these names, and ``scripts/generate_frontend_assets.py``
renders them into ``web/static/submission_contract.js`` and ``fastq_pairing.js``.
Change a rule here, regenerate, and the browser and the server agree.
"""

from __future__ import annotations

import re

# 样本编号: letters/digits first, then letters, digits, dot, underscore, hyphen.
SAMPLE_ID_MAX_LENGTH = 64
SAMPLE_ID_PATTERN = r"[A-Za-z0-9][A-Za-z0-9._-]{0,%d}" % (SAMPLE_ID_MAX_LENGTH - 1)
SAMPLE_ID_RE = re.compile(SAMPLE_ID_PATTERN)

# Per-sample profile columns (行覆盖 / 本批默认 inherit these), in storage order.
SAMPLE_PROFILE_FIELDS = (
    "display_name",
    "species_name",
    "strain_code",
    "sample_type",
    "submitter",
    "collected_on",
    "notes",
)
# Fields that belong to the whole 测序批次 and only come from 本批默认.
BATCH_FIELDS = ("batch_label", "platform")


# SPAdes k-mer list: comma-separated positive integers, each odd and at most 127.
KMER_MAX = 127
KMER_LIST_PATTERN = r"[1-9][0-9]*(,[1-9][0-9]*)*"
KMER_LIST_RE = re.compile(KMER_LIST_PATTERN)


def kmer_text_valid(text: object) -> bool:
    if not isinstance(text, str) or not KMER_LIST_RE.fullmatch(text):
        return False
    return all(int(item) <= KMER_MAX and int(item) % 2 == 1 for item in text.split(","))


def sample_id_valid(value: object) -> bool:
    return isinstance(value, str) and bool(SAMPLE_ID_RE.fullmatch(value))
