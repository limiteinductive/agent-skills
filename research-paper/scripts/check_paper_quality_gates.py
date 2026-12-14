#!/usr/bin/env python3
"""Quantitative Paper Quality Gates for AI-Assisted Scientific Writing.

Empirically calibrated against a 10-paper NeurIPS 2026 / late-2026 ML & systems
reference corpus. Evaluates a compiled PDF (and optional companion LaTeX directory)
on 6 MUST-PASS anti-Goodhart gates and 3 ADVISORY rhythm/layout diagnostics.

Usage:
    nice -n 15 env OMP_NUM_THREADS=2 python3 scripts/check_paper_quality_gates.py paper/main.pdf
    nice -n 15 env OMP_NUM_THREADS=2 python3 scripts/check_paper_quality_gates.py paper/main.pdf --compare-corpus /tmp/ref_papers
"""

from __future__ import annotations

import argparse
import dataclasses
import glob
import html
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

try:
    import numpy as np
    from PIL import Image

    HAS_PIL_NUMPY = True
except ImportError:
    HAS_PIL_NUMPY = False


# ---------------------------------------------------------------------------
# Constants & Lexicons
# ---------------------------------------------------------------------------

FUNC_WORDS: frozenset[str] = frozenset(
    {
        "the",
        "of",
        "and",
        "to",
        "in",
        "a",
        "is",
        "that",
        "for",
        "on",
        "with",
        "as",
        "by",
        "we",
        "are",
        "from",
        "at",
        "this",
        "which",
        "an",
        "or",
        "be",
        "can",
        "our",
        "it",
        "not",
        "each",
        "over",
        "into",
        "when",
        "only",
        "under",
    }
)

# Surgical, zero-false-positive LLM throat-clearing & promotional puffery lexicon.
# Deliberately excludes standard technical English ("significant", "robust", "novel").
STRICT_SLOP_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (label, re.compile(pat, re.IGNORECASE))
    for label, pat in [
        ("crucially", r"\bcrucially\b"),
        ("notably", r"\bnotably\b"),
        ("remarkably", r"\bremarkably\b"),
        ("seamlessly", r"\bseamlessly\b"),
        ("unlock*", r"\bunlock(?:s|ed|ing)?\b"),
        ("unleash*", r"\bunleash(?:es|ed|ing)?\b"),
        ("delve*", r"\bdelv(?:e|es|ed|ing)\b"),
        ("underscore*", r"\bunderscor(?:e|es|ed|ing)\b"),
        ("testament", r"\btestament\b"),
        ("tapestry", r"\btapestry\b"),
        ("pivotal", r"\bpivotal\b"),
        ("paramount", r"\bparamount\b"),
        ("groundbreaking", r"\bgroundbreaking\b"),
        ("paradigm shift", r"\bparadigm\s+shift\b"),
        ("synergy", r"\bsynerg(?:y|istic)\b"),
        ("holistic*", r"\bholistic(?:ally)?\b"),
        ("meticulously", r"\bmeticulously\b"),
        ("effortlessly", r"\beffortlessly\b"),
        ("boasts", r"\bboasts\b"),
        ("harness*", r"\bharness(?:es|ed|ing)?\b"),
        ("bolster*", r"\bbolster(?:s|ed|ing)?\b"),
        ("spearhead*", r"\bspearhead(?:s|ed|ing)?\b"),
        ("overarching", r"\boverarching\b"),
        ("multifaceted", r"\bmultifaceted\b"),
        ("realm", r"\brealm\b"),
    ]
)

# Internal lab/repo artifacts, raw commit hashes, and unexpanded insider tokens.
INSIDER_CODENAME_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (label, re.compile(pat))
    for label, pat in [
        ("git_commit_hash", r"\b(?:revision|commit|sha|rev)\s+[0-9a-f]{7,40}\b"),
        ("hex_hash_token", r"\b(?=[0-9a-f]{10,40}\b)(?:[0-9]+[a-f]|[a-f]+[0-9])[0-9a-f]*\b"),
        ("snake_case_ident", r"\b[a-z]{2,}_[a-z0-9_]{2,}\b"),
    ]
)

UNIVERSAL_ACRONYMS: frozenset[str] = frozenset(
    {
        "GPU",
        "GPUS",
        "CPU",
        "CPUS",
        "TPU",
        "TPUS",
        "LLM",
        "LLMS",
        "MOE",
        "MLP",
        "API",
        "RAM",
        "VRAM",
        "SRAM",
        "DRAM",
        "HBM",
        "CUDA",
        "NVLINK",
        "PCI",
        "PCIE",
        "FP",
        "BF",
        "INT",
        "NLL",
        "PPL",
        "KL",
        "MSE",
        "MAE",
        "SGD",
        "ADAM",
        "ADAMW",
        "RL",
        "RLHF",
        "RLVR",
        "SFT",
        "DPO",
        "PPO",
        "GRPO",
        "BOS",
        "EOS",
        "PAD",
        "KV",
        "QKV",
        "GQA",
        "MHA",
        "MLA",
        "SSM",
        "RNN",
        "CNN",
        "GNN",
        "OOM",
        "FLOP",
        "FLOPS",
        "TFLOPS",
        "GFLOPS",
        "GB",
        "MB",
        "KB",
        "TB",
        "MS",
        "US",
        "NS",
        "CI",
        "CIS",
        "SE",
        "STD",
        "IID",
        "OOD",
        "PDF",
        "URL",
        "AI",
        "ML",
        "NLP",
        "CV",
        "MATH",
        "GSM",
        "MMLU",
        "AIME",
        "GLUE",
        "ARXIV",
        "NEURIPS",
        "ICML",
        "ICLR",
        "ACL",
        "EMNLP",
        "NAACL",
        "JMLR",
        "IEEE",
        "ACM",
        "USA",
        "UK",
        "EU",
        "II",
        "III",
        "IV",
        "VI",
        "VII",
        "VIII",
        "IX",
        "FIG",
        "TAB",
        "SEC",
        "EQ",
        "APP",
        "MAX",
        "MIN",
        "AVG",
        "SUM",
        "TOP",
        "LOG",
        "EXP",
        "MOD",
        "SIN",
        "COS",
        "FFN",
        "GEMM",
        "GEMV",
        "NCCL",
        "SIMD",
        "SIMT",
        "NUMA",
        "NVIDIA",
        "AMD",
        "RTX",
        "JAX",
        "FSDP",
        "LSE",
        "EMA",
        "PCA",
        "SVD",
        "LHS",
        "RHS",
        "SOTA",
    }
)

REF_HEADING_RE = re.compile(
    r"^\s*(?:\d+\.?\s+)?(?:"
    r"R\s?EFERENCES|References|"
    r"B\s?IBLIOGRAPHY|Bibliography|"
    r"A\s?CKNOWLEDG(?:E)?MENTS|Acknowledg(?:e)?ments|"
    r"B\s?ROADER\s+I\s?MPACT|Broader\s+Impact"
    r")\s*$"
)

FIG_TAB_CAPTION_RE = re.compile(
    r"^\s*(?:Figure|Fig\.|F\s?IGURE|Table|Tab\.|T\s?ABLE)\s+\d+(?:\s*[:.]|\s+(?:\([a-z]\)|[A-Z]))"
)
ALGO_CAPTION_RE = re.compile(r"^\s*(?:Algorithm|A\s?LGORITHM)\s+\d+\b")
ALGO_LINE_RE = re.compile(r"^\s*(?:\d+\s*:|Require:|Ensure:|Input:|Output:)\s+")

PAGE_RE = re.compile(r'<page width="([^"]+)" height="([^"]+)">(.*?)</page>', re.S)
BLOCK_RE = re.compile(
    r'<block xMin="([^"]+)" yMin="([^"]+)" xMax="([^"]+)" yMax="([^"]+)">(.*?)</block>',
    re.S,
)
LINE_RE = re.compile(
    r'<line xMin="([^"]+)" yMin="([^"]+)" xMax="([^"]+)" yMax="([^"]+)">(.*?)</line>',
    re.S,
)
WORD_RE = re.compile(r"<word [^>]+>(.*?)</word>")

# Number cleaning & extraction patterns
CITE_BRACKET_RE = re.compile(r"\[(?:\d+(?:\s*[–\-—,]\s*\d+)*)\]")
AUTHOR_YEAR_RE = re.compile(
    r"\b(?:et al\.?,?\s*|&\s+[A-Z][a-z]+,?\s*)\(?(?:19|20)\d{2}[a-z]?\)?"
)
STRUCT_REF_RE = re.compile(
    r"\b(?:Section|Sections|Sec\.|Figure|Figures|Fig\.|Figs\.|Table|Tables|Tab\.|"
    r"Equation|Equations|Eq\.|Eqs\.|Algorithm|Proposition|Theorem|Lemma|Corollary|"
    r"Appendix|Appendices|Step|Line|Rule|Part|Challenge|Phase|Stage)\s*\(?[A-Z]?\d+(?:\.\d+)*[a-z]?\)?",
    re.IGNORECASE,
)
PROPER_MODEL_RE = re.compile(
    r"\b(?:Qwen\d*(?:-[0-9A-Za-z.]+)*|Llama-?[0-9.]+(?:-[0-9A-Za-z.]+)*|"
    r"DeepSeek-(?:V\d+|R\d+)(?:-[0-9A-Za-z.]+)*|OLMoE(?:-[0-9A-Za-z.]+)*|"
    r"Mixtral-[0-9A-Za-z.]+|GPT-\d+[0-9A-Za-z.-]*|KIMI-K\d+|"
    r"MATH-500|GSM8K|AIME\d*|LongBenchV\d+|Proof-Pile-\d+|FlashAttention-\d+|"
    r"H100|H200|A100|B200|V100|RTX\d*|SM\d+|FP\d+|BF\d+|INT\d+|C4|R3|L2|L1)\b",
    re.IGNORECASE,
)

CLEAN_NUM_RE = re.compile(r"(?<![A-Za-z])\d+(?:,\d{3})*(?:\.\d+)?(?![A-Za-z])")
DENSE_NUM_RE = re.compile(
    r"(?<![A-Za-z])(?:"
    r"\d+(?:,\d{3})*\.\d+(?:%|×|x\b)?"
    r"|\d+(?:,\d{3})*(?:\.\d+)?(?:%|×)"
    r"|\d{1,3}(?:,\d{3})+"
    r"|10\s*[\^⁻\-]+\s*\d+"
    r")"
)
HIGH_PREC_RE = re.compile(r"(?<![A-Za-z])\d+\.\d{3,}(?![A-Za-z0-9])")


# ---------------------------------------------------------------------------
# Data Structures
# ---------------------------------------------------------------------------


@dataclasses.dataclass
class PassageOffense:
    kind: str  # "paragraph" | "caption"
    index: int
    page: int
    words: int
    dense_nums: int
    clean_nums: int
    high_prec_nums: int
    echoed_nums: int
    semicolons: int
    severity: float
    reasons: list[str]
    preview: str
    sample_tokens: list[str]
    tex_loc: str | None = None


@dataclasses.dataclass
class GateResult:
    gate_id: str
    tier: str  # "MUST_PASS" | "ADVISORY"
    name: str
    passed: bool
    value_str: str
    threshold_str: str
    ref_band_str: str
    detail: str


# ---------------------------------------------------------------------------
# Thresholds (Calibrated on 10-paper NeurIPS 2026 / late-2026 ML/Systems Corpus)
# ---------------------------------------------------------------------------

THRESHOLDS: dict[str, float] = {
    "dense_num_per_100w_max": 1.25,  # Ref med 0.56, P10-P90 0.26-1.08 (9/10 <= 1.25)
    "max_para_dense_max": 8.0,  # Ref med 4.5,  P10-P90 2.9-7.3   (9/10 <= 8)
    "visual_echo_per_100w_max": 0.50,  # Ref med 0.20, P10-P90 0.02-0.28 (9/10 <= 0.50)
    "cap_median_words_max": 45.0,  # Ref med 28.0, P10-P90 22.6-54.3 (8/10 <= 45w; 1-2 line target <=32w)
    "cap_max_words_max": 95.0,  # Ref med 87.5, P10-P90 41.0-99.4 (blocks >95w mini-essay captions)
    "strict_slop_per_1kw_max": 0.50,  # Ref med 0.23, P10-P90 0.00-0.81
    "box_ink_mean_min": 14.0,  # Ref med 20.1%, P10-P90 15.5-24.0% (at 72 DPI)
    "box_ink_mean_max": 25.0,
    "box_ink_max_max": 29.0,  # Ref med 24.8%, P10-P90 19.5-28.6% (at 72 DPI)
    "white_rows_mean_min": 20.0,  # Ref med 25.9%, P10-P90 22.0-31.8% (at 72 DPI)
    # Advisory thresholds
    "clean_num_per_100w_max": 4.00,  # Ref med 2.34, P10-P90 1.46-3.49
    "high_prec_per_100w_max": 0.20,  # Ref med 0.00, P10-P90 0.00-0.11 (10/10 <= 0.15)
    "semicolons_per_1kw_max": 4.20,  # Ref med 2.20, P10-P90 0.37-3.49 (10/10 <= 4.18)
    "parens_per_100w_max": 1.50,  # Ref med 1.01, P10-P90 0.51-1.32
    "sent_mean_words_max": 25.5,  # Ref med 22.2, P10-P90 20.2-24.8 (10/10 <= 25.3)
    "words_per_page_min": 300.0,  # Ref med 411,  P10-P90 335-499
    "words_per_page_max": 515.0,
}


# ---------------------------------------------------------------------------
# PDF & LaTeX Parsing
# ---------------------------------------------------------------------------


def normalize_ligatures(text: str) -> str:
    text = html.unescape(text)
    for src, dst in (
        ("\ufb00", "ff"),
        ("\ufb01", "fi"),
        ("\ufb02", "fl"),
        ("\ufb03", "ffi"),
        ("\ufb04", "ffl"),
        ("\u2212", "-"),
    ):
        text = text.replace(src, dst)
    return text


def clean_prose_for_numbers(text: str) -> str:
    t = CITE_BRACKET_RE.sub(" [CITE] ", text)
    t = AUTHOR_YEAR_RE.sub(" (CITE) ", t)
    t = STRUCT_REF_RE.sub(" REF ", t)
    t = PROPER_MODEL_RE.sub(" MODELID ", t)
    return t


def normalize_dense_token(tok: str) -> str:
    return tok.strip().rstrip("%×x").replace(",", "")


def count_words(text: str) -> int:
    return sum(1 for w in text.split() if re.search(r"[A-Za-z0-9]", w))


def parse_pdf_bbox(
    pdf_path: Path,
) -> tuple[int, int, list[tuple[int, str]], list[tuple[int, str]], list[tuple[int, str]], int]:
    """Extract geometric main-body prose paragraphs, captions, and non-prose blocks."""
    if shutil.which("pdftotext") is None:
        raise RuntimeError("Required binary 'pdftotext' not found in PATH.")

    xml_str = subprocess.check_output(
        ["pdftotext", "-bbox-layout", str(pdf_path), "-"],
        text=True,
        stderr=subprocess.DEVNULL,
        errors="replace",
    )
    pages_raw = PAGE_RE.findall(xml_str)
    total_pages = len(pages_raw)

    captions: list[tuple[int, str]] = []
    raw_prose_paras: list[tuple[int, float, str]] = []
    non_prose_texts: list[tuple[int, str]] = []
    ref_page_idx = total_pages + 1
    unresolved_qmarks = 0

    hit_refs = False
    for pno, (pw_s, ph_s, pbody) in enumerate(pages_raw, 1):
        if hit_refs:
            break
        pw, ph = float(pw_s), float(ph_s)
        blocks = BLOCK_RE.findall(pbody)

        abstract_y: float | None = None
        if pno == 1:
            for _, by0, _, _, bbody in blocks:
                lines = LINE_RE.findall(bbody)
                if not lines:
                    continue
                btxt = " ".join(
                    normalize_ligatures(" ".join(WORD_RE.findall(lb)))
                    for *_, lb in lines
                ).strip()
                if re.match(r"^(?:A\s?BSTRACT|Abstract)\b", btxt):
                    abstract_y = float(by0)
                    break

        for bx0_s, by0_s, bx1_s, by1_s, bbody in blocks:
            bx0, by0, bx1, by1 = float(bx0_s), float(by0_s), float(bx1_s), float(by1_s)
            if by1 < 0.055 * ph or by0 > 0.935 * ph:
                continue

            lines_parsed: list[tuple[float, float, float, float, str]] = []
            for lx0_s, ly0_s, lx1_s, ly1_s, lbody in LINE_RE.findall(bbody):
                words = [normalize_ligatures(w) for w in WORD_RE.findall(lbody)]
                ltxt = " ".join(w for w in words if w).strip()
                if not ltxt:
                    continue
                lines_parsed.append(
                    (float(lx0_s), float(ly0_s), float(lx1_s), float(ly1_s), ltxt)
                )

            if not lines_parsed:
                continue

            cut_idx: int | None = None
            if pno >= 5:
                for li, (*_, ltxt) in enumerate(lines_parsed):
                    if REF_HEADING_RE.match(ltxt):
                        cut_idx = li
                        hit_refs = True
                        ref_page_idx = pno
                        break
            if cut_idx is not None:
                lines_parsed = lines_parsed[:cut_idx]
                if not lines_parsed:
                    break

            if pno == 1:
                if abstract_y is not None and by1 < abstract_y:
                    continue
                if abstract_y is None and by0 < 0.22 * ph and (bx1 - bx0) < 0.75 * pw:
                    continue

            full_btxt = " ".join(x[4] for x in lines_parsed)
            unresolved_qmarks += len(re.findall(r"(?:\?\?|\[\?\s*\]|\(\?\)|(?<!\w)\?\s*\])", full_btxt))
            full_btxt = re.sub(r"([a-zA-Z])-\s+([a-z])", r"\1\2", full_btxt)
            full_btxt = re.sub(r"^(?:A\s?BSTRACT|Abstract)\s*[:.—\-]?\s*", "", full_btxt)

            if FIG_TAB_CAPTION_RE.match(full_btxt):
                line_gaps = [
                    lines_parsed[i][1] - lines_parsed[i - 1][3]
                    for i in range(1, len(lines_parsed))
                ]
                med_gap = statistics.median(line_gaps) if line_gaps else 3.0
                cap_lines = [lines_parsed[0][4]]
                rest_lines = []
                in_rest = False
                for i in range(1, len(lines_parsed)):
                    gap = lines_parsed[i][1] - lines_parsed[i - 1][3]
                    if not in_rest and gap > max(6.0, 1.8 * max(1.5, med_gap)):
                        in_rest = True
                    if in_rest:
                        rest_lines.append(lines_parsed[i])
                    else:
                        cap_lines.append(lines_parsed[i][4])
                cap_str = re.sub(r"([a-zA-Z])-\s+([a-z])", r"\1\2", " ".join(cap_lines))
                captions.append((pno, cap_str))
                if not rest_lines:
                    continue
                lines_parsed = rest_lines

            if ALGO_CAPTION_RE.match(full_btxt):
                non_prose_texts.append((pno, full_btxt))
                continue

            if sum(1 for *_, ltxt in lines_parsed if ALGO_LINE_RE.match(ltxt)) >= 2:
                non_prose_texts.append((pno, full_btxt))
                continue

            b_left = min(x[0] for x in lines_parsed)
            b_right = max(x[2] for x in lines_parsed)
            if (b_right - b_left) < 0.34 * pw and len(lines_parsed) <= 12:
                non_prose_texts.append((pno, full_btxt))
                continue

            line_gaps = [
                lines_parsed[i][1] - lines_parsed[i - 1][3]
                for i in range(1, len(lines_parsed))
            ]
            med_gap = statistics.median(line_gaps) if line_gaps else 3.0

            sub_paras: list[list[tuple[float, float, float, float, str]]] = []
            cur = [lines_parsed[0]]
            for i in range(1, len(lines_parsed)):
                lx0, ly0, _, _, _ = lines_parsed[i]
                _, _, prev_lx1, prev_ly1, prev_txt = lines_parsed[i - 1]
                dx = lx0 - b_left
                gap = ly0 - prev_ly1
                prev_ended_sentence = bool(re.search(r"[.?!:]\"?\)?\]?$", prev_txt))
                prev_short_right = (b_right - prev_lx1) > 18.0
                if (7.5 <= dx <= 32.0 and prev_ended_sentence) or (
                    gap > max(5.2, 1.45 * max(1.5, med_gap))
                    and (prev_ended_sentence or prev_short_right)
                ):
                    sub_paras.append(cur)
                    cur = [lines_parsed[i]]
                else:
                    cur.append(lines_parsed[i])
            sub_paras.append(cur)

            for sp in sub_paras:
                ptxt = " ".join(x[4] for x in sp)
                ptxt = re.sub(r"([a-zA-Z])-\s+([a-z])", r"\1\2", ptxt)
                ptxt = re.sub(r"^(?:A\s?BSTRACT|Abstract)\s*[:.—\-]?\s*", "", ptxt)
                words = ptxt.split()
                alpha_words = [
                    re.sub(r"^[^a-zA-Z]+|[^a-zA-Z]+$", "", w) for w in words
                ]
                alpha_words = [w for w in alpha_words if len(w) >= 2 and w.isalpha()]
                func_cnt = sum(1 for w in alpha_words if w.lower() in FUNC_WORDS)
                has_punct = bool(re.search(r"[.?!](?:\s|$|\)|\]|\")", ptxt))
                avg_lw = len(words) / max(1, len(sp))

                is_standard_prose = (
                    len(alpha_words) >= 16
                    and (len(alpha_words) / max(1, len(words))) >= 0.48
                    and (func_cnt / max(1, len(alpha_words))) >= 0.13
                    and avg_lw >= 4.5
                    and has_punct
                )
                is_numeric_prose = (
                    len(alpha_words) >= 4
                    and len(words) >= 8
                    and func_cnt >= 2
                    and (func_cnt / max(1, len(alpha_words))) >= 0.15
                    and avg_lw >= 4.5
                    and has_punct
                    and len(DENSE_NUM_RE.findall(ptxt)) >= 3
                )
                if is_standard_prose or is_numeric_prose:
                    raw_prose_paras.append((pno, sp[0][0] - b_left, ptxt))
                else:
                    non_prose_texts.append((pno, ptxt))

            if hit_refs:
                break

    prose: list[tuple[int, str]] = []
    for pno, first_dx, ptxt in raw_prose_paras:
        if (
            prose
            and pno == prose[-1][0] + 1
            and first_dx < 6.0
            and not re.search(r"[.?!:]\"?\)?\]?$", prose[-1][1].strip())
            and not re.match(
                r"^(?:\d+(?:\.\d+)*\s+[A-Z]|[A-Z][A-Za-z0-9\- ]{1,32}\.\s+[A-Z])",
                ptxt.strip(),
            )
        ):
            prose[-1] = (prose[-1][0], prose[-1][1] + " " + ptxt)
        else:
            prose.append((pno, ptxt))

    return (
        total_pages,
        min(total_pages + 1, ref_page_idx),
        prose,
        captions,
        non_prose_texts,
        unresolved_qmarks,
    )


def measure_visual_pages(
    pdf_path: Path, ref_page_idx: int, total_pages: int, dpi: int = 72
) -> dict[str, float]:
    """Render main-body pages via pdftoppm and measure margin-cropped ink and whitespace."""
    if not HAS_PIL_NUMPY or shutil.which("pdftoppm") is None:
        return {
            "full_ink_mean": -1.0,
            "full_ink_max": -1.0,
            "box_ink_mean": -1.0,
            "box_ink_max": -1.0,
            "white_rows_mean": -1.0,
        }

    last_full_body = max(1, min(total_pages, ref_page_idx - 1))
    with tempfile.TemporaryDirectory() as td:
        out_prefix = os.path.join(td, "p")
        subprocess.check_call(
            [
                "pdftoppm",
                "-gray",
                "-r",
                str(dpi),
                "-f",
                "1",
                "-l",
                str(last_full_body),
                str(pdf_path),
                out_prefix,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        imgs = sorted(glob.glob(out_prefix + "*.pgm") + glob.glob(out_prefix + "*.png"))
        full_inks_mean_pool: list[float] = []
        full_inks_all: list[float] = []
        box_inks_mean_pool: list[float] = []
        box_inks_all: list[float] = []
        white_rows_mean_pool: list[float] = []
        for idx, img_path in enumerate(imgs, 1):
            arr = np.asarray(Image.open(img_path), dtype=np.uint8)
            ink = arr < 235
            fi = float(ink.mean())
            full_inks_all.append(fi)
            skip_mean = idx == 1 and len(imgs) > 2
            if not skip_mean:
                full_inks_mean_pool.append(fi)
            row_has_ink = ink.mean(axis=1) > 0.005
            col_has_ink = ink.mean(axis=0) > 0.005
            if row_has_ink.any() and col_has_ink.any():
                r_idx = np.where(row_has_ink)[0]
                c_idx = np.where(col_has_ink)[0]
                sub = ink[r_idx[0] : r_idx[-1] + 1, c_idx[0] : c_idx[-1] + 1]
                bi = float(sub.mean())
                box_inks_all.append(bi)
                if not skip_mean:
                    box_inks_mean_pool.append(bi)
                    white_rows_mean_pool.append(float((sub.mean(axis=1) < 0.005).mean()))

    return {
        "full_ink_mean": statistics.mean(full_inks_mean_pool) * 100.0 if full_inks_mean_pool else 0.0,
        "full_ink_max": max(full_inks_all) * 100.0 if full_inks_all else 0.0,
        "box_ink_mean": statistics.mean(box_inks_mean_pool) * 100.0 if box_inks_mean_pool else 0.0,
        "box_ink_max": max(box_inks_all) * 100.0 if box_inks_all else 0.0,
        "white_rows_mean": statistics.mean(white_rows_mean_pool) * 100.0 if white_rows_mean_pool else 0.0,
    }


def is_acronym_defined(acr: str, full_text: str) -> bool:
    """Check parenthetical definition, cited proper-baseline name, or nearby initialism."""
    if re.search(
        rf"\(\s*{re.escape(acr)}(?:[\s,;:\)]|$)|\b{re.escape(acr)}\s*\([A-Za-z]",
        full_text,
    ):
        return True
    # Cited proper baseline / benchmark name (e.g., "EAGLE [21]" or "THOR (Zuo et al., 2022)")
    if re.search(
        rf"\b{re.escape(acr)}\s*(?:\[\d|\([A-Z][a-z]+\s+et\s+al\.)",
        full_text,
    ):
        return True
    # Check +/- 15 words around any occurrence for ordered initial letters (e.g. EPLB -> expert-parallel load balancer)
    letters = [ch.lower() for ch in acr if ch.isalpha()]
    if len(letters) < 3:
        return True
    tokens = re.findall(r"[A-Za-z]+(?:-[A-Za-z]+)*|\S+", full_text)
    for idx, tok in enumerate(tokens):
        if acr in tok:
            win = tokens[max(0, idx - 14) : min(len(tokens), idx + 15)]
            initials: list[str] = []
            for w in win:
                if acr in w:
                    continue
                for sub in w.split("-"):
                    if sub and sub[0].isalpha():
                        initials.append(sub[0].lower())
            # Subsequence check for acronym letters in nearby words
            pos = 0
            for ch in initials:
                if ch == letters[pos]:
                    pos += 1
                    if pos == len(letters):
                        return True
    return False


# ---------------------------------------------------------------------------
# Optional Companion LaTeX Inspection (.tex + .log)
# ---------------------------------------------------------------------------


def inspect_tex_companion(
    pdf_path: Path, tex_dir: Path | None
) -> tuple[list[tuple[str, int, str]], set[str], list[str]]:
    """Load .tex paragraphs/lines for source pinpointing, visual numbers, and .log warnings."""
    if tex_dir is None:
        return [], set(), []
    if not tex_dir.is_dir():
        raise FileNotFoundError(f"TeX directory not found: {tex_dir}")

    macros: dict[str, str] = {}
    for tf in sorted(tex_dir.rglob("*.tex")):
        if "archive" in tf.parts:
            continue
        txt = tf.read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r"\\newcommand\{\\([A-Za-z]+)\}\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}", txt):
            val = m.group(2).replace("{,}", ",")
            val = re.sub(r"\$([+\-])\$", r"\1", val)
            macros[m.group(1)] = val

    def expand_macros(s: str) -> str:
        def repl(m: re.Match[str]) -> str:
            name = m.group(1)
            return macros.get(name, m.group(0))

        return re.sub(r"\\([A-Za-z]+)\{\}|\\([A-Za-z]+)(?![A-Za-z])", lambda m: macros.get(m.group(1) or m.group(2), m.group(0)), s)

    tex_lines_index: list[tuple[str, int, bool, str]] = []
    tex_visual_nums: set[str] = set()

    for tf in sorted(tex_dir.rglob("*.tex")):
        if "archive" in tf.parts or tf.name == "numbers.tex":
            continue
        rel = str(tf.relative_to(tex_dir))
        lines = tf.read_text(encoding="utf-8", errors="replace").splitlines()
        is_fig_or_table_file = tf.parent.name == "figures" or tf.name.startswith(
            ("table", "fig")
        )
        for lno, raw_ln in enumerate(lines, 1):
            stripped = raw_ln.strip()
            if not stripped or stripped.startswith("%"):
                continue
            is_cap_line = "\\caption" in stripped
            expanded = expand_macros(stripped)
            if is_fig_or_table_file:
                for tok in DENSE_NUM_RE.findall(expanded):
                    norm = normalize_dense_token(tok)
                    if ("." in tok or "%" in tok or "×" in tok) and len(norm) >= 3:
                        tex_visual_nums.add(norm)
            plain = re.sub(r"\\[a-zA-Z]+\*?\{([^{}]*)\}", r" \1 ", expanded)
            plain = re.sub(r"\\[a-zA-Z]+", " ", plain)
            plain = re.sub(r"[{}$~]", " ", plain)
            plain = re.sub(r"\s+", " ", plain).strip()
            if len(plain) >= 25:
                tex_lines_index.append((rel, lno, is_cap_line, plain))

    # Inspect companion .log file
    log_warnings: list[str] = []
    log_candidates = [
        pdf_path.with_suffix(".log"),
        tex_dir / (pdf_path.stem + ".log"),
        tex_dir / "main.log",
    ]
    seen_logs: set[Path] = set()
    for lp in log_candidates:
        if lp.is_file() and lp.resolve() not in seen_logs:
            seen_logs.add(lp.resolve())
            log_txt = lp.read_text(encoding="utf-8", errors="replace")
            for m in re.finditer(
                r"Overfull \\[hv]box \(([0-9.]+)pt too (?:wide|high)\)[^\n]*", log_txt
            ):
                if float(m.group(1)) > 2.0:
                    log_warnings.append(m.group(0).strip())
            for pat in (
                r"(?:LaTeX|Package \w+) Warning: Reference [^\n]+ undefined[^\n]*",
                r"(?:LaTeX|Package \w+) Warning: Citation [^\n]+ undefined[^\n]*",
                r"(?:LaTeX|Package \w+) Warning: There were undefined (?:references|citations)\.",
                r"! Undefined control sequence\.[^\n]*",
            ):
                for m in re.finditer(pat, log_txt):
                    log_warnings.append(m.group(0).strip())
            break
    if not seen_logs:
        log_warnings.append("Missing LaTeX .log file (compile with `tectonic --keep-logs` or `pdflatex` to verify zero warnings/undefined refs).")

    return tex_lines_index, tex_visual_nums, log_warnings


def match_tex_location(
    passage_text: str,
    tex_index: list[tuple[str, int, bool, str]],
    want_caption: bool = False,
) -> str | None:
    """Match an extracted PDF paragraph or caption back to file.tex:line."""
    if not tex_index:
        return None
    words = [
        w.lower()
        for w in re.findall(r"[A-Za-z]{4,}", passage_text[:240])
        if w.lower() not in FUNC_WORDS
        and w.lower() not in {"figure", "table"}
    ][:12]
    if len(words) < 3:
        return None
    best_score = 0
    best_loc: str | None = None
    for rel, lno, is_cap_line, plain in tex_index:
        if want_caption != is_cap_line:
            continue
        low = plain.lower()
        score = sum(1 for w in words if w in low)
        if score > best_score and score >= max(3, int(0.45 * len(words))):
            best_score = score
            best_loc = f"{rel}:{lno}"
    return best_loc


# ---------------------------------------------------------------------------
# Core Paper Evaluation
# ---------------------------------------------------------------------------


def evaluate_paper(
    pdf_path: Path,
    tex_dir: Path | None = None,
    *,
    skip_visual: bool = False,
    custom_ban_patterns: tuple[tuple[str, re.Pattern[str]], ...] = (),
) -> dict[str, Any]:
    t0 = time.perf_counter()
    (
        total_pages,
        ref_page_idx,
        prose,
        captions,
        non_prose,
        unresolved_qmarks,
    ) = parse_pdf_bbox(pdf_path)

    tex_index, tex_visual_nums, log_warnings = inspect_tex_companion(pdf_path, tex_dir)

    full_prose = "\n\n".join(t for _, t in prose)
    raw_words = count_words(full_prose)
    if raw_words == 0:
        raise RuntimeError(
            "Extracted zero body prose words from PDF (scanned/image-only PDF or parser failure)."
        )
    n_words = raw_words
    body_pages = max(1, ref_page_idx - 1)

    cleaned_prose = clean_prose_for_numbers(full_prose)
    clean_nums_all = CLEAN_NUM_RE.findall(cleaned_prose)
    dense_nums_all = DENSE_NUM_RE.findall(cleaned_prose)
    high_prec_all = HIGH_PREC_RE.findall(cleaned_prose)

    # Visual (table + figure) dense number pool
    non_prose_text = "\n".join(t for _, t in non_prose)
    visual_num_set = {
        normalize_dense_token(tok)
        for tok in DENSE_NUM_RE.findall(non_prose_text)
        if ("." in tok or "%" in tok or "×" in tok)
        and len(normalize_dense_token(tok)) >= 3
    } | tex_visual_nums

    prose_dec_tokens = [
        normalize_dense_token(tok)
        for tok in dense_nums_all
        if ("." in tok or "%" in tok or "×" in tok)
        and len(normalize_dense_token(tok)) >= 3
    ]
    echoed_tokens_all = [t for t in prose_dec_tokens if t in visual_num_set]

    # Per-paragraph metrics & offense ranking
    para_dense_counts: list[int] = []
    offenders: list[PassageOffense] = []

    for idx, (pno, ptxt) in enumerate(prose, 1):
        pw = max(1, count_words(ptxt))
        cp = clean_prose_for_numbers(ptxt)
        p_clean = CLEAN_NUM_RE.findall(cp)
        p_dense = DENSE_NUM_RE.findall(cp)
        p_hiprec = HIGH_PREC_RE.findall(cp)
        p_echo = [
            tok
            for tok in p_dense
            if ("." in tok or "%" in tok or "×" in tok)
            and normalize_dense_token(tok) in visual_num_set
        ]
        p_semi = ptxt.count(";")
        para_dense_counts.append(len(p_dense))

        reasons: list[str] = []
        severity = 0.0
        dense_rate = len(p_dense) * 100.0 / pw
        if len(p_dense) > THRESHOLDS["max_para_dense_max"]:
            reasons.append(
                f"number-wall ({len(p_dense)} dense nums > {int(THRESHOLDS['max_para_dense_max'])})"
            )
            severity += (len(p_dense) - THRESHOLDS["max_para_dense_max"]) * 2.0
        if pw >= 45 and dense_rate > THRESHOLDS["dense_num_per_100w_max"] * 2.0:
            reasons.append(f"dense rate {dense_rate:.1f}/100w")
            severity += dense_rate
        if len(p_echo) >= 4:
            reasons.append(f"{len(p_echo)} table/figure echoes")
            severity += len(p_echo) * 1.2
        if len(p_hiprec) >= 3:
            reasons.append(f"{len(p_hiprec)} 3+dec spreadsheet floats")
            severity += len(p_hiprec) * 1.5
        if p_semi >= 3:
            reasons.append(f"{p_semi} semicolons")
            severity += p_semi * 0.8

        if reasons:
            offenders.append(
                PassageOffense(
                    kind="paragraph",
                    index=idx,
                    page=pno,
                    words=pw,
                    dense_nums=len(p_dense),
                    clean_nums=len(p_clean),
                    high_prec_nums=len(p_hiprec),
                    echoed_nums=len(p_echo),
                    semicolons=p_semi,
                    severity=round(severity, 2),
                    reasons=reasons,
                    preview=ptxt[:135] + ("..." if len(ptxt) > 135 else ""),
                    sample_tokens=p_dense[:12],
                    tex_loc=match_tex_location(ptxt, tex_index),
                )
            )

    # Captions & caption offenders
    cap_lens: list[int] = []
    for idx, (pno, ctxt) in enumerate(captions, 1):
        cw = count_words(ctxt)
        cap_lens.append(cw)
        c_dense = DENSE_NUM_RE.findall(clean_prose_for_numbers(ctxt))
        c_semi = ctxt.count(";")
        reasons = []
        severity = 0.0
        if cw > THRESHOLDS["cap_max_words_max"]:
            reasons.append(
                f"caption exceeds max ({cw}w > {int(THRESHOLDS['cap_max_words_max'])}w)"
            )
            severity += (cw - THRESHOLDS["cap_max_words_max"]) * 0.45 + 6.0
        elif cw > THRESHOLDS["cap_median_words_max"]:
            reasons.append(
                f"caption above 1-2 line target ({cw}w > {int(THRESHOLDS['cap_median_words_max'])}w)"
            )
            severity += (cw - THRESHOLDS["cap_median_words_max"]) * 0.25
        if reasons:
            offenders.append(
                PassageOffense(
                    kind="caption",
                    index=idx,
                    page=pno,
                    words=cw,
                    dense_nums=len(c_dense),
                    clean_nums=len(c_dense),
                    high_prec_nums=0,
                    echoed_nums=0,
                    semicolons=c_semi,
                    severity=round(severity, 2),
                    reasons=reasons,
                    preview=ctxt[:135] + ("..." if len(ctxt) > 135 else ""),
                    sample_tokens=c_dense[:8],
                    tex_loc=match_tex_location(ctxt, tex_index, want_caption=True),
                )
            )

    offenders.sort(key=lambda x: x.severity, reverse=True)

    # Sentences & syntactic diagnostics
    sent_txt = re.sub(
        r"\b(?:et al|Fig|Figs|Tab|Sec|Eq|Eqs|vs|e\.g|i\.e|cf|Dr|Prof)\.",
        "ABBR",
        full_prose,
    )
    sents = [
        s.strip()
        for s in re.split(r"(?<=[.?!])\s+(?=[A-Z0-9(])", sent_txt)
        if len(s.split()) >= 4
    ]
    sent_lens = [len(s.split()) for s in sents]
    sent_mean_w = statistics.mean(sent_lens) if sent_lens else 0.0

    semicolons_1kw = full_prose.count(";") * 1000.0 / n_words
    all_parens = re.findall(r"\([^()]{2,140}\)", cleaned_prose)
    prose_parens = [
        p
        for p in all_parens
        if "CITE" not in p
        and not re.match(r"^\(\s*(?:[a-z]|[ivx]+|\d+|REF)\s*\)$", p, re.IGNORECASE)
    ]
    parens_100w = len(prose_parens) * 100.0 / n_words

    # Slop, insider jargon & unexplained acronyms
    slop_hits: list[str] = []
    slop_count = 0
    for label, pat in STRICT_SLOP_PATTERNS:
        found = pat.findall(full_prose)
        if found:
            slop_count += len(found)
            slop_hits.append(f"{label}×{len(found)}")
    strict_slop_1kw = slop_count * 1000.0 / n_words

    jargon_hits: list[str] = []
    jargon_spans: list[tuple[int, int]] = []
    for label, pat in INSIDER_CODENAME_PATTERNS:
        for m in pat.finditer(full_prose):
            s0, s1 = m.span()
            if any(not (s1 <= a0 or s0 >= a1) for a0, a1 in jargon_spans):
                continue
            jargon_spans.append((s0, s1))
            jargon_hits.append(f"{label}:'{m.group(0)}'")

    all_body_txt = (
        full_prose
        + "\n"
        + "\n".join(c for _, c in captions)
        + "\n"
        + non_prose_text
    )
    custom_spans: list[tuple[int, int]] = []
    for label, pat in custom_ban_patterns:
        for m in pat.finditer(all_body_txt):
            s0, s1 = m.span()
            if any(not (s1 <= a0 or s0 >= a1) for a0, a1 in custom_spans):
                continue
            custom_spans.append((s0, s1))
            jargon_hits.append(f"{label}:'{m.group(0)}'")
    # Collapse small-caps spacing like "V E XPERT" before scanning uppercase acronyms
    prose_no_smallcaps = re.sub(r"\b([A-Z])\s+([A-Z]{3,7})\b", r"\1\2", full_prose)
    prose_no_smallcaps = re.sub(r"\b([A-Z])\s+([A-Z]{4,8})\b", r"\1\2", prose_no_smallcaps)
    acr_counts: dict[str, int] = {}
    for acr in re.findall(r"\b[A-Z]{3,7}\b", prose_no_smallcaps):
        if acr not in UNIVERSAL_ACRONYMS:
            acr_counts[acr] = acr_counts.get(acr, 0) + 1
    undef_acrs = [
        acr
        for acr, cnt in sorted(acr_counts.items())
        if cnt >= 2
        and not is_acronym_defined(acr, all_body_txt)
        and acr.capitalize() not in full_prose
    ]

    # Epistemic checks (paper-wide uncertainty + explicit limitations)
    has_limitations = bool(
        re.search(
            r"\b(?:Limitation|Limitations|claim has limits|does not help|where [a-z]+ fail)\b",
            all_body_txt,
            re.IGNORECASE,
        )
    )
    has_uncertainty = bool(
        re.search(
            r"(?:±|\b95%\s*CI\b|\bconfidence interval\b|\bstandard error\b|\bs\.e\.\b|\bp\s*[=<]\s*0\.\d+|\bseed)",
            all_body_txt,
            re.IGNORECASE,
        )
    )

    vis = measure_visual_pages(pdf_path, ref_page_idx, total_pages)

    metrics = {
        "body_pages": body_pages,
        "total_pages": total_pages,
        "n_paras": len(prose),
        "n_words": n_words,
        "words_per_page": n_words / body_pages,
        "n_captions": len(captions),
        "floats_per_page": len(captions) / body_pages,
        "clean_num_per_100w": len(clean_nums_all) * 100.0 / n_words,
        "dense_num_per_100w": len(dense_nums_all) * 100.0 / n_words,
        "high_prec_per_100w": len(high_prec_all) * 100.0 / n_words,
        "max_para_dense": max(para_dense_counts) if para_dense_counts else 0,
        "visual_echo_per_100w": len(echoed_tokens_all) * 100.0 / n_words,
        "cap_median_words": float(statistics.median(cap_lens)) if cap_lens else 0.0,
        "cap_max_words": max(cap_lens) if cap_lens else 0,
        "cap_share_pct": sum(cap_lens) * 100.0 / n_words,
        "sent_mean_words": sent_mean_w,
        "semicolons_per_1kw": semicolons_1kw,
        "parens_per_100w": parens_100w,
        "strict_slop_per_1kw": strict_slop_1kw,
        "jargon_leak_count": len(jargon_hits),
        "undef_acronym_count": len(undef_acrs),
        "unresolved_qmarks": unresolved_qmarks,
        "log_warning_count": len(log_warnings),
        "has_limitations": has_limitations,
        "has_uncertainty": has_uncertainty,
        **vis,
        "elapsed_sec": round(time.perf_counter() - t0, 3),
    }

    gates = build_gate_results(
        metrics, slop_hits, jargon_hits, undef_acrs, log_warnings, skip_visual=skip_visual
    )

    return {
        "pdf": str(pdf_path),
        "tex_dir": str(tex_dir) if tex_dir else None,
        "metrics": metrics,
        "gates": [dataclasses.asdict(g) for g in gates],
        "offenders": [dataclasses.asdict(o) for o in offenders],
        "slop_hits": slop_hits,
        "jargon_hits": jargon_hits,
        "undef_acronyms": undef_acrs,
        "log_warnings": log_warnings,
    }


def build_gate_results(
    m: dict[str, Any],
    slop_hits: list[str],
    jargon_hits: list[str],
    undef_acrs: list[str],
    log_warnings: list[str],
    *,
    skip_visual: bool = False,
) -> list[GateResult]:
    gates: list[GateResult] = []

    # G1: Prose Dense Number Density
    gates.append(
        GateResult(
            gate_id="G1",
            tier="MUST_PASS",
            name="Prose Empirical Number Density",
            passed=m["dense_num_per_100w"] <= THRESHOLDS["dense_num_per_100w_max"],
            value_str=f"{m['dense_num_per_100w']:.2f} / 100w",
            threshold_str=f"<= {THRESHOLDS['dense_num_per_100w_max']:.2f} / 100w",
            ref_band_str="Med 0.56 (P10-P90: 0.26-1.08)",
            detail="Decimals, %, ×, comma-thousands, 10^k in running prose (excl. citations/refs/model IDs).",
        )
    )

    # G2: Single-Paragraph Number-Wall Ceiling
    gates.append(
        GateResult(
            gate_id="G2",
            tier="MUST_PASS",
            name="Paragraph Number-Wall Ceiling",
            passed=m["max_para_dense"] <= THRESHOLDS["max_para_dense_max"],
            value_str=f"{int(m['max_para_dense'])} dense nums",
            threshold_str=f"<= {int(THRESHOLDS['max_para_dense_max'])} dense nums",
            ref_band_str="Med 4.5 (P10-P90: 2.9-7.1)",
            detail="Absolute max dense empirical numbers in any single prose paragraph (blocks fluff-padding).",
        )
    )

    # G3: Table/Figure-to-Prose Cell Echo Rate
    gates.append(
        GateResult(
            gate_id="G3",
            tier="MUST_PASS",
            name="Table/Figure-to-Prose Echo Rate",
            passed=m["visual_echo_per_100w"] <= THRESHOLDS["visual_echo_per_100w_max"],
            value_str=f"{m['visual_echo_per_100w']:.2f} / 100w",
            threshold_str=f"<= {THRESHOLDS['visual_echo_per_100w_max']:.2f} / 100w",
            ref_band_str="Med 0.20 (P10-P90: 0.02-0.27)",
            detail="Rate at which running prose recites dense numbers already displayed in tables/figures.",
        )
    )

    # G4: Caption Economy
    g4_ok = (
        m["cap_median_words"] <= THRESHOLDS["cap_median_words_max"]
        and m["cap_max_words"] <= THRESHOLDS["cap_max_words_max"]
    )
    gates.append(
        GateResult(
            gate_id="G4",
            tier="MUST_PASS",
            name="Figure & Table Caption Economy",
            passed=g4_ok,
            value_str=f"med {m['cap_median_words']:.0f}w, max {int(m['cap_max_words'])}w",
            threshold_str=(
                f"med <= {int(THRESHOLDS['cap_median_words_max'])}w, "
                f"max <= {int(THRESHOLDS['cap_max_words_max'])}w"
            ),
            ref_band_str="Med 28w (P10-P90: 23-54w)",
            detail=f"Keeps captions to 1-2 crisp lines; caption share = {m['cap_share_pct']:.1f}% of prose words.",
        )
    )

    # G5: LLM Cliché, Puffery & Insider-Jargon Hygiene
    g5_ok = (
        m["strict_slop_per_1kw"] <= THRESHOLDS["strict_slop_per_1kw_max"]
        and m["jargon_leak_count"] == 0
        and m["undef_acronym_count"] == 0
    )
    g5_issues = (
        ([f"slop({', '.join(slop_hits)})"] if slop_hits else [])
        + ([f"jargon({', '.join(jargon_hits[:4])})"] if jargon_hits else [])
        + ([f"undef_acr({', '.join(undef_acrs[:5])})"] if undef_acrs else [])
    )
    gates.append(
        GateResult(
            gate_id="G5",
            tier="MUST_PASS",
            name="Cliché, Jargon & Acronym Hygiene",
            passed=g5_ok,
            value_str=(
                f"slop {m['strict_slop_per_1kw']:.2f}/1kw, "
                f"leaks {m['jargon_leak_count'] + m['undef_acronym_count']}"
            ),
            threshold_str=f"slop <= {THRESHOLDS['strict_slop_per_1kw_max']:.2f}/1kw, leaks = 0",
            ref_band_str="Med 0.23/1kw, 0 leaks",
            detail="; ".join(g5_issues) if g5_issues else "Zero clichés, commit hashes, codenames, or undefined acronyms.",
        )
    )

    # G6: Visual Page Breathing Room & Build Hygiene
    vis_available = m["box_ink_mean"] >= 0.0
    if vis_available:
        vis_ok = (
            THRESHOLDS["box_ink_mean_min"]
            <= m["box_ink_mean"]
            <= THRESHOLDS["box_ink_mean_max"]
            and m["box_ink_max"] <= THRESHOLDS["box_ink_max_max"]
            and m["white_rows_mean"] >= THRESHOLDS["white_rows_mean_min"]
        )
        vis_val = f"ink {m['box_ink_mean']:.1f}%/{m['box_ink_max']:.1f}%, ws {m['white_rows_mean']:.1f}%"
        g6_detail = (
            f"Text-box ink mean {m['box_ink_mean']:.1f}% (max {m['box_ink_max']:.1f}%), "
            f"blank scanlines {m['white_rows_mean']:.1f}%, "
            f"??={m['unresolved_qmarks']}, log_warns={m['log_warning_count']}."
        )
    else:
        vis_ok = skip_visual
        vis_val = "ink N/A (skipped)" if skip_visual else "ink N/A (missing pillow/numpy/pdftoppm)"
        g6_detail = (
            f"Visual ink check unavailable (install: pip install pillow numpy; brew install poppler — or pass --skip-visual). "
            f"??={m['unresolved_qmarks']}, log_warns={m['log_warning_count']}."
        )
    build_ok = m["unresolved_qmarks"] == 0 and m["log_warning_count"] == 0
    if log_warnings:
        g6_detail += f" First warn: {log_warnings[0]}"
    gates.append(
        GateResult(
            gate_id="G6",
            tier="MUST_PASS",
            name="Visual Page Density & Build Hygiene",
            passed=vis_ok and build_ok,
            value_str=f"{vis_val}, err {m['unresolved_qmarks'] + m['log_warning_count']}",
            threshold_str="ink 14-25% (max<=29%), ws>=20%, err=0",
            ref_band_str="Ink Med 20.1%, WS Med 25.9%",
            detail=g6_detail,
        )
    )

    # A1: Total Quantitative Load & 3+ Decimal Precision Mix
    a1_ok = (
        m["clean_num_per_100w"] <= THRESHOLDS["clean_num_per_100w_max"]
        and m["high_prec_per_100w"] <= THRESHOLDS["high_prec_per_100w_max"]
    )
    gates.append(
        GateResult(
            gate_id="A1",
            tier="ADVISORY",
            name="Total Numeric & 3+Dec Precision Load",
            passed=a1_ok,
            value_str=f"all {m['clean_num_per_100w']:.2f}/100w, 3+dec {m['high_prec_per_100w']:.2f}/100w",
            threshold_str=(
                f"all <= {THRESHOLDS['clean_num_per_100w_max']:.2f}/100w, "
                f"3+dec <= {THRESHOLDS['high_prec_per_100w_max']:.2f}/100w"
            ),
            ref_band_str="All Med 2.34, 3+dec Med 0.00",
            detail="Diagnoses hyperparameter-wall recipes and 4-decimal float dumps in prose.",
        )
    )

    # A2: Compound Clause-Packing Rhythm
    a2_ok = (
        m["semicolons_per_1kw"] <= THRESHOLDS["semicolons_per_1kw_max"]
        and m["parens_per_100w"] <= THRESHOLDS["parens_per_100w_max"]
        and m["sent_mean_words"] <= THRESHOLDS["sent_mean_words_max"]
    )
    gates.append(
        GateResult(
            gate_id="A2",
            tier="ADVISORY",
            name="Compound Clause-Packing Rhythm",
            passed=a2_ok,
            value_str=(
                f"semi {m['semicolons_per_1kw']:.1f}/1kw, "
                f"par {m['parens_per_100w']:.2f}/100w, "
                f"sent {m['sent_mean_words']:.1f}w"
            ),
            threshold_str="semi <= 4.2/1kw, par <= 1.50/100w, sent <= 25.5w",
            ref_band_str="Semi Med 2.2, Par Med 1.01, Sent Med 22.2w",
            detail="Catches edited-LLM habit of splicing 3 caveats per sentence via semicolons & parentheticals.",
        )
    )

    # A3: Page Word Pacing & Epistemic Completeness
    a3_ok = (
        THRESHOLDS["words_per_page_min"]
        <= m["words_per_page"]
        <= THRESHOLDS["words_per_page_max"]
        and m["floats_per_page"] >= 0.50
        and m["has_limitations"]
        and m["has_uncertainty"]
    )
    gates.append(
        GateResult(
            gate_id="A3",
            tier="ADVISORY",
            name="Page Word Pacing & Epistemic Scope",
            passed=a3_ok,
            value_str=(
                f"{m['words_per_page']:.0f} w/pg, "
                f"{m['floats_per_page']:.2f} flt/pg, "
                f"lim={'Y' if m['has_limitations'] else 'N'}, "
                f"unc={'Y' if m['has_uncertainty'] else 'N'}"
            ),
            threshold_str="300-515 w/pg, >=0.50 flt/pg, lim=Y, unc=Y",
            ref_band_str="Med 411 w/pg (P10-P90: 335-499)",
            detail="Checks comfortable per-page prose pacing plus explicit limitations and paper-wide uncertainty.",
        )
    )

    return gates


# ---------------------------------------------------------------------------
# Reporting & Corpus Comparison
# ---------------------------------------------------------------------------


def quantile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    pos = q * (len(sorted_vals) - 1)
    lo, hi = int(math.floor(pos)), int(math.ceil(pos))
    return sorted_vals[lo] + (pos - lo) * (sorted_vals[hi] - sorted_vals[lo])


def print_report(result: dict[str, Any], top_n: int) -> None:
    m = result["metrics"]
    gates = result["gates"]
    must_gates = [g for g in gates if g["tier"] == "MUST_PASS"]
    adv_gates = [g for g in gates if g["tier"] == "ADVISORY"]
    must_pass_cnt = sum(1 for g in must_gates if g["passed"])
    adv_pass_cnt = sum(1 for g in adv_gates if g["passed"])

    print(f"=== Paper Quality Gates: {result['pdf']} ===")
    print(
        f"Main body: {m['body_pages']} pages (of {m['total_pages']}), "
        f"{m['n_paras']} paragraphs, {m['n_words']} prose words, "
        f"{m['n_captions']} fig/table captions | runtime {m['elapsed_sec']:.2f}s"
    )
    if result["tex_dir"]:
        print(f"Companion TeX dir: {result['tex_dir']}")
    print(
        f"Summary: MUST_PASS {must_pass_cnt}/{len(must_gates)} passed | "
        f"ADVISORY {adv_pass_cnt}/{len(adv_gates)} clean\n"
    )

    for g in gates:
        status = "PASS" if g["passed"] else ("FAIL" if g["tier"] == "MUST_PASS" else "WARN")
        print(
            f"[{status:4s}] {g['gate_id']} ({g['tier']:9s}) {g['name']:36s} | "
            f"Value: {g['value_str']:28s} | Gate: {g['threshold_str']} | Ref: {g['ref_band_str']}"
        )
        if not g["passed"]:
            print(f"       -> {g['detail']}")

    offenders = result["offenders"][:top_n]
    if offenders:
        print(f"\n=== Top {len(offenders)} Offending Passages (Ranked by Severity) ===")
        for rank, off in enumerate(offenders, 1):
            loc = f", {off['tex_loc']}" if off["tex_loc"] else ""
            print(
                f"{rank:2d}. [{off['kind'].upper()} #{off['index']} | p.{off['page']}{loc} | "
                f"{off['words']}w | severity={off['severity']:.1f}] "
                f"{'; '.join(off['reasons'])}"
            )
            print(f"    Preview: {off['preview']}")
            if off["sample_tokens"]:
                print(f"    Dense tokens (first {len(off['sample_tokens'])}): {', '.join(off['sample_tokens'])}")


def print_corpus_comparison(target: dict[str, Any], corpus_dir: Path) -> None:
    ref_pdfs = sorted(corpus_dir.glob("*.pdf"))
    if not ref_pdfs:
        print(f"\nNo reference PDFs found in {corpus_dir}", file=sys.stderr)
        return
    ref_results = [evaluate_paper(p, tex_dir=None) for p in ref_pdfs]
    keys = [
        "dense_num_per_100w",
        "max_para_dense",
        "visual_echo_per_100w",
        "cap_median_words",
        "cap_max_words",
        "strict_slop_per_1kw",
        "box_ink_mean",
        "box_ink_max",
        "white_rows_mean",
        "clean_num_per_100w",
        "high_prec_per_100w",
        "semicolons_per_1kw",
        "parens_per_100w",
        "sent_mean_words",
        "words_per_page",
    ]
    print(f"\n=== Empirical Calibration vs {len(ref_results)} Reference Papers ({corpus_dir}) ===")
    print(
        f"{'Metric':24s} | {'Ref Min':>8s} {'Ref P10':>8s} {'Ref Med':>8s} "
        f"{'Ref P90':>8s} {'Ref Max':>8s} | {'Target':>8s}"
    )
    print("-" * 88)
    for k in keys:
        vals = sorted(float(r["metrics"][k]) for r in ref_results)
        tval = float(target["metrics"][k])
        print(
            f"{k:24s} | {vals[0]:8.2f} {quantile(vals, 0.10):8.2f} {quantile(vals, 0.50):8.2f} "
            f"{quantile(vals, 0.90):8.2f} {vals[-1]:8.2f} | {tval:8.2f}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check quantitative scientific writing quality gates on a compiled PDF."
    )
    parser.add_argument("pdf", type=Path, help="Path to compiled paper PDF (e.g. paper/main.pdf)")
    parser.add_argument(
        "--tex-dir",
        type=Path,
        default=None,
        help="Optional companion LaTeX directory (auto-detected if main.tex is alongside PDF)",
    )
    parser.add_argument(
        "--no-tex",
        action="store_true",
        help="Disable companion .tex/.log inspection (pure PDF mode)",
    )
    parser.add_argument(
        "--compare-corpus",
        type=Path,
        default=None,
        help="Optional directory of reference PDFs (e.g. /tmp/ref_papers) for percentile table",
    )
    parser.add_argument(
        "--top-offenders",
        type=int,
        default=10,
        help="Number of worst offending paragraphs/captions to report (default: 10)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero on ADVISORY warnings as well as MUST_PASS failures",
    )
    parser.add_argument(
        "--ban-pattern",
        action="append",
        default=[],
        help="Additional case-insensitive regex pattern(s) for project-specific internal codenames to ban across prose, captions, and tables",
    )
    parser.add_argument(
        "--skip-visual",
        action="store_true",
        help="Allow G6 to pass when pillow/numpy/pdftoppm are unavailable for visual ink checks",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args()

    custom_ban_patterns: list[tuple[str, re.Pattern[str]]] = []
    for i, pat in enumerate(args.ban_pattern):
        try:
            custom_ban_patterns.append((f"custom_ban_{i+1}", re.compile(pat, re.IGNORECASE)))
        except re.error as exc:
            parser.error(f"Invalid --ban-pattern {pat!r}: {exc}")

    if not args.pdf.is_file():
        err = {
            "ok": False,
            "error": {
                "code": "PDF_NOT_FOUND",
                "message": f"PDF not found: {args.pdf}",
                "hint": "Compile the paper first (e.g. tectonic --keep-logs paper/main.tex).",
            },
        }
        if args.json:
            print(json.dumps(err))
        else:
            print(f"Error: {err['error']['message']}", file=sys.stderr)
        return 2

    tex_dir = args.tex_dir
    if tex_dir is not None and not tex_dir.is_dir():
        err = {
            "ok": False,
            "error": {
                "code": "TEX_DIR_NOT_FOUND",
                "message": f"TeX directory not found: {tex_dir}",
                "hint": "Pass an existing --tex-dir or omit it / use --no-tex.",
            },
        }
        if args.json:
            print(json.dumps(err))
        else:
            print(f"Error: {err['error']['message']}", file=sys.stderr)
        return 2
    if not args.no_tex and tex_dir is None:
        candidate = args.pdf.parent
        if any(candidate.glob("*.tex")):
            tex_dir = candidate

    try:
        result = evaluate_paper(
            args.pdf,
            tex_dir=tex_dir,
            skip_visual=args.skip_visual,
            custom_ban_patterns=tuple(custom_ban_patterns),
        )
    except (RuntimeError, subprocess.CalledProcessError, OSError) as exc:
        err = {
            "ok": False,
            "error": {
                "code": "TOOL_ERROR",
                "message": str(exc),
                "hint": "Ensure poppler (pdftotext/pdftoppm) is installed and the PDF is valid.",
            },
        }
        if args.json:
            print(json.dumps(err))
        else:
            print(f"Tool error: {exc} (ensure poppler/pdftotext is installed and PDF is valid)", file=sys.stderr)
        return 3

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print_report(result, top_n=args.top_offenders)
        if args.compare_corpus is not None:
            print_corpus_comparison(result, args.compare_corpus)

    must_failed = any(
        not g["passed"] for g in result["gates"] if g["tier"] == "MUST_PASS"
    )
    adv_failed = any(
        not g["passed"] for g in result["gates"] if g["tier"] == "ADVISORY"
    )
    if must_failed or (args.strict and adv_failed):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
