from .extractors import PHONE_PATTERN
from .operator_names import OPERATOR_NAMES, OPERATOR_PATTERN, OPERATOR_CONTEXT_DISTANCE, OPERATOR_CONTEXT_WEIGHT


def generic_phone_number(candidate: dict, original_text: str, connection, candidates: list[dict]) -> dict:
    raw, number = candidate["matched"], candidate["number"]
    if PHONE_PATTERN.fullmatch(raw) is None:
        return {"rank": -1, "reason": "Substring does not match the generic phone-number format"}
    digits = number.lstrip("+")
    if len(digits) <= 7:
        base, reason = 0.10, "4–7 digits: treated as subscriber-only"
    elif number.startswith("+"):
        base, reason = 0.70, "8–15 digits with an explicit + prefix"
    else:
        base, reason = 0.40, "8–15 digits without an explicit + prefix"
    closeness = len(number) / len(raw)
    return {"rank": round(base + 0.20 * closeness, 4),
            "reason": f"{reason}; weight = {base:.2f} + 0.20 × {closeness:.4f}"}


def russian_area_code(candidate: dict, original_text: str, connection, candidates: list[dict]) -> dict:
    number = candidate["number"]
    digits = number.lstrip("+")
    if not number.startswith("+") and len(digits) <= 7:
        return {"rank": 0, "reason": "Area code missing: subscriber-only number"}
    lookup = None
    if number.startswith("+"):
        if len(digits) == 11 and digits.startswith("7"):
            lookup = int(digits)
    elif len(digits) == 10:
        lookup = int("7" + digits)
    elif len(digits) == 11 and digits[0] in "78":
        lookup = int("7" + digits[1:])
    if lookup is None:
        return {"rank": -1, "reason": "No Russian area found: expected 10 national digits or 11 digits starting with 7/8 (+7 internationally)"}
    rows = connection.execute(
        "SELECT areacode_name, validity FROM area_codes "
        "WHERE number_from <= ? AND number_to >= ? "
        "ORDER BY validity, number_from, number_to, areacode_name", (lookup, lookup)
    ).fetchall()
    if not rows:
        return {"rank": -1, "reason": "No Russian area found in the table"}
    if any(not row[1] for row in rows):
        return {"rank": -1, "reason": "Disabled range: " + "; ".join(row[0] for row in rows if not row[1])}
    return {"rank": 1, "reason": "Enabled range: " + "; ".join(row[0] for row in rows)}


def nearby_operator_name(candidate: dict, original_text: str, connection, candidates: list[dict]) -> dict:
    import re
    names = list(OPERATOR_NAMES)
    operators = []
    for mention in OPERATOR_PATTERN.finditer(original_text):
        neighbors = []
        for neighbor in candidates:
            if neighbor["end"] <= mention.start():
                gap = original_text[neighbor["end"]:mention.start()]
            elif mention.end() <= neighbor["start"]:
                gap = original_text[mention.end():neighbor["start"]]
            else:
                continue
            if len(gap) <= OPERATOR_CONTEXT_DISTANCE and not re.search(r"[;.!?\r\n]", gap):
                neighbors.append((len(gap), neighbor))
        if not neighbors:
            continue
        distance = min(item[0] for item in neighbors)
        nearest = [neighbor for gap, neighbor in neighbors if gap == distance]
        if len(nearest) != 1 or (nearest[0]["start"], nearest[0]["end"]) != (candidate["start"], candidate["end"]):
            continue
        name = names[int(mention.lastgroup.removeprefix("operator_"))]
        if name not in operators:
            operators.append(name)
    return {"rank": OPERATOR_CONTEXT_WEIGHT if operators else 0,
            "reason": "Nearby operator name: " + ", ".join(operators) if operators else "No unambiguous nearby operator name"}
