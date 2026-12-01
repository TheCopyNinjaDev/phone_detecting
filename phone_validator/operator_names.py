import re

OPERATOR_NAMES = {
    "MegaFon": r"megafon|мегафон|megaфон",
    "MTS": r"mts|мтс",
    "Beeline": r"beeline|билайн",
    "T2": r"tele2|теле2|t2|т2",
    "Yota": r"yota|йота",
    "GLONASS": r"glonass|глонасс",
}
OPERATOR_CONTEXT_DISTANCE = 24
OPERATOR_CONTEXT_WEIGHT = 0.8
OPERATOR_PATTERN = re.compile(
    r"(?<![^\W\d_])(?:" + "|".join(
        f"(?P<operator_{index}>{aliases})"
        for index, aliases in enumerate(OPERATOR_NAMES.values())
    ) + r")(?![^\W\d_])",
    re.IGNORECASE,
)

