import re
from .operator_names import OPERATOR_PATTERN

MIN_DIGITS = 4
MAX_DIGITS = 15
PHONE_PATTERN = re.compile(
    r"\+?(?:\([0-9]+\)|[0-9]+)"
    r"(?:[\s.\-]*(?:\([0-9]+\)|[0-9]+))*"
)
DIGIT_GROUP = re.compile(r"[0-9]+")


def make_candidate(text: str, start: int, end: int) -> dict:
    raw = text[start:end]
    digits = re.sub(r"[^0-9]", "", raw)
    return {"matched": raw, "number": ("+" if raw.startswith("+") else "") + digits,
            "start": start, "end": end}


def regex_extractor(text: str) -> list[dict]:
    searchable = OPERATOR_PATTERN.sub(lambda match: "_" * len(match.group()), text)
    candidates = []
    for match in PHONE_PATTERN.finditer(searchable):
        candidate = make_candidate(text, match.start(), match.end())
        if MIN_DIGITS <= len(candidate["number"].lstrip("+")) <= MAX_DIGITS:
            candidates.append(candidate)
    return candidates


def greedy_extractor(text: str) -> list[dict]:
    candidates = []
    start = None
    end = 0
    count = 0
    for group in DIGIT_GROUP.finditer(text):
        if start is None:
            start = group.start()
        count += len(group.group())
        end = group.end()
        if count > MAX_DIGITS:
            # Discard the whole batch, including this indivisible overflow group.
            start, count = None, 0
        elif count == MAX_DIGITS:
            candidates.append(make_candidate(text, start, end))
            start, count = None, 0
    if start is not None and MIN_DIGITS <= count < MAX_DIGITS:
        candidates.append(make_candidate(text, start, end))
    return candidates


def russian_greedy_extractor(text: str) -> list[dict]:
    """EX02 mechanics with full Russian number lengths: 10 national / 11 with prefix.

    Start at +7, 7, 8 or 9; never inside a digit group. Preserve an explicit +7.
    Emit at 11 digits. At EOF accept 10. Overflow discards the whole batch,
    including its final indivisible digit group, exactly as EX02 does.
    """
    candidates = []
    start = None
    end = 0
    count = 0
    for group in DIGIT_GROUP.finditer(text):
        if start is None:
            if group.group()[0] not in '789':
                continue
            prefix = group.start() - 1
            while prefix >= 0 and text[prefix].isspace():
                prefix -= 1
            if prefix >= 0 and text[prefix] == '+':
                if group.group()[0] != '7':
                    continue
                start = prefix
            else:
                start = group.start()
        count += len(group.group())
        end = group.end()
        if count > 11:
            start, count = None, 0
        elif count == 11:
            candidates.append(make_candidate(text, start, end))
            start, count = None, 0
    if start is not None and count == 10:
        candidates.append(make_candidate(text, start, end))
    return candidates
