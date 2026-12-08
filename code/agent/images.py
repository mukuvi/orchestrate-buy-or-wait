from __future__ import annotations

import os
import re
import shutil
import subprocess

TOKEN_PATTERN = re.compile(r"\d[\d,.\s]*\d|\d")

PRIORITY = (
    ("net pay", 6),
    ("amount payable", 5),
    ("grand total", 5),
    ("total amount", 5),
    ("total bill", 5),
    ("total order", 5),
    ("total", 4),
    ("amount due", 3),
    ("amount", 2),
    ("bill", 2),
    ("balance", 1),
)


class OcrError(RuntimeError):
    pass


class OcrEngine:
    def __init__(self, command=None):
        self.command = command or os.environ.get("TESSERACT_CMD") or shutil.which("tesseract")
        self.available = bool(self.command)

    def read_text(self, image_path):
        if not self.available:
            raise OcrError("tesseract not available")
        result = subprocess.run(
            [self.command, str(image_path), "stdout", "--psm", "6"],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if result.returncode != 0:
            raise OcrError(result.stderr.strip() or "tesseract failed")
        return result.stdout


def parse_token(token):
    token = token.replace(" ", "").strip(".,")
    if not token:
        return None
    if "," in token and "." in token:
        if token.rfind(",") > token.rfind("."):
            token = token.replace(".", "").replace(",", ".")
        else:
            token = token.replace(",", "")
    elif "," in token:
        parts = token.split(",")
        if len(parts[-1]) == 2:
            token = token.replace(",", ".")
        else:
            token = token.replace(",", "")
    digits = re.sub(r"\D", "", token)
    if len(digits) > 10:
        return None
    try:
        return float(token)
    except ValueError:
        return None


def numbers_in(line, formatted_only=False):
    values = []
    for match in TOKEN_PATTERN.finditer(line):
        raw = match.group(0)
        formatted = "," in raw or "." in raw
        if formatted_only and not formatted:
            continue
        value = parse_token(raw)
        if value is None or value < 0.5 or value > 5e9:
            continue
        values.append(value)
    return values


def line_rank(line):
    lowered = line.lower()
    if "subtotal" in lowered:
        return 0
    rank = 0
    for token, weight in PRIORITY:
        if token in lowered:
            rank = max(rank, weight)
    return rank


def extract_total(text):
    best_rank = 0
    best_value = None
    for line in text.splitlines():
        rank = line_rank(line)
        if rank == 0:
            continue
        values = numbers_in(line, formatted_only=True)
        if not values:
            continue
        candidate = max(values)
        if rank > best_rank or (rank == best_rank and best_value is not None and candidate > best_value):
            best_rank = rank
            best_value = candidate
    if best_value is not None:
        return best_value
    pool = []
    for line in text.splitlines():
        if re.search(r"tax ref|employee no|printed|ref no|contact|account|date|pan", line.lower()):
            continue
        pool.extend(numbers_in(line, formatted_only=True))
    if not pool:
        return None
    pool.sort()
    return pool[-1]


def read_image_amount(image_path, command=None):
    engine = OcrEngine(command)
    text = engine.read_text(image_path)
    return extract_total(text), text
