"""Additional text-only extractors/rules; original spans and engine contract unchanged."""
import re
import unicodedata
from urllib.parse import urlsplit

# One character in, one character out: every match offset remains an original offset.
CHARACTERS = str.maketrans({
    '＋': '+', '（': '(', '）': ')', '＿': '_', '：': ':', '，': ',', '．': '.',
    **{c: '-' for c in '‐‑‒–—−－'},
    **{c: ' ' for c in '\u200b\u200c\u200d\ufeff\u2060'},
})
PHONE_RUN = re.compile(r'(?:\+\s*)?\(?[0-9][0-9oOоО]*(?:[\s().,:_\-\ufe0f\u20e3]+[0-9oOоО]+)*\)?[\ufe0f\u20e3]*')
DIGITS = re.compile(r'[0-9oOоО]+')
ZERO_LETTERS = str.maketrans('oOоО', '0000')


def fold_text(text):
    return ''.join(str(unicodedata.decimal(c)) if c.isdecimal() else c.translate(CHARACTERS) for c in text)


def candidate_at(text, folded, start, end):
    raw = folded[start:end]
    digits = ''.join(DIGITS.findall(raw)).translate(ZERO_LETTERS)
    return {'matched': text[start:end], 'number': ('+' if raw.startswith('+') else '') + digits,
            'start': start, 'end': end}


def typography_extractor(text):
    """Phone punctuation, Unicode decimal digits/keycaps, and O-as-zero."""
    folded = fold_text(text)
    result = []
    for match in PHONE_RUN.finditer(folded):
        c = candidate_at(text, folded, match.start(), match.end())
        if 4 <= len(c['number'].lstrip('+')) <= 15:
            result.append(c)
    return result


def mobile_number(number):
    """Russian mobile *shape*, not an allocation or ownership guarantee."""
    if re.fullmatch(r'9[0-9]{9}', number):
        return '8' + number
    if re.fullmatch(r'[78]9[0-9]{9}', number):
        return '8' + number[1:]
    if re.fullmatch(r'\+79[0-9]{9}', number):
        return '8' + number[2:]
    return None


def russian_mobile_extractor(text):
    """Canonical mobile candidates; recover whole groups after date/time/newline boundaries."""
    folded = fold_text(text)
    result = []
    for match in PHONE_RUN.finditer(folded):
        spans = [(match.start(), match.end())]
        whole = candidate_at(text, folded, *spans[0])
        if mobile_number(whole['number']) is None:
            # Commas/newlines can delimit a date or previous sentence from a phone.
            # Never split an indivisible digit group or cut to a target digit count.
            spans = []
            for part in re.finditer(r'[^,\r\n]+', match.group()):
                for inner in PHONE_RUN.finditer(part.group()):
                    spans.append((match.start()+part.start()+inner.start(),
                                  match.start()+part.start()+inner.end()))
        for start, end in spans:
            c = candidate_at(text, folded, start, end)
            number = mobile_number(c['number'])
            if number is not None:
                c['number'] = number
                result.append(c)
    return result


# These regions supply -1 evidence, not hard exclusions: all other weights survive.
DATE = r'(?<!\d)(?:0?[1-9]|[12]\d|3[01])[./](?:0?[1-9]|1[0-2])(?:[./](?:19|20)\d{2})?(?!\d)'
TIME = r'(?<!\d)(?:[01]?\d|2[0-3]):[0-5]\d(?!\d)'
AMOUNT = r'(?<!\d)\d+(?:[ \t\u00a0\u202f.,]\d+)*\s*(?:руб(?:лей|ля|ль)?\.?|₽|usd|eur|доллар(?:ов|а)?|евро)(?!\w)'
IDENTIFIER = (r'\b(?:номер\s+(?:заявки|обращения|договора|заказа)|договор|лот|'
              r'кадастровый\s+номер|код\s+(?:из\s+sms|подтверждения))\s*[:№]?\s*'
              r'[a-zа-яё]*\d[\d\s.:/_-]*')


def nonphone_regions(text):
    folded = fold_text(text)
    regions = []
    for pattern, reason in [(DATE, 'Date'), (TIME, 'Time'), (AMOUNT, 'Amount with currency'),
                            (IDENTIFIER, 'Explicit non-phone identifier')]:
        for match in re.finditer(pattern, folded, re.I):
            # Label is part of the evidence; offsets still refer to the original text.
            regions.append((match.start(), match.end(), reason))
    for match in re.finditer(r'https?://[^\s<>«»"\u201d]+', text, re.I):
        try:
            url = urlsplit(match.group().rstrip('.,;!?'))
        except ValueError:
            url = None
        if url and url.netloc.lower() in ('wa.me', 'www.wa.me') and re.fullmatch(r'/[0-9]+/?', url.path):
            continue
        regions.append((match.start(), match.end(), 'Digits inside a non-contact URL'))
    for match in re.finditer(r'(?<!\w)@[\w.]+', text):
        regions.append((match.start(), match.end(), 'Digits inside a username'))
    return regions


def nonphone_context(candidate, original_text, connection, candidates):
    reasons = sorted({reason for start, end, reason in nonphone_regions(original_text)
                      if candidate['start'] < end and start < candidate['end']})
    return {'rank': -1 if reasons else 0,
            'reason': '; '.join(reasons) if reasons else 'No explicit date, currency, identifier, or non-contact link context'}


def russian_mobile_shape(candidate, original_text, connection, candidates):
    number = mobile_number(candidate['number'])
    return {'rank': 1 if number else -1,
            'reason': 'Russian mobile format; canonical candidate ' + number if number else
                      'Not a complete Russian mobile format (10 digits starting 9, or 11 starting 79/89)'}


def representation_evidence(candidate, original_text, connection, candidates):
    raw = candidate['matched']
    folded = fold_text(raw)
    if PHONE_RUN.fullmatch(folded) is None:
        return {'rank': 0, 'reason': 'No typography-only interpretation of the entire substring'}
    parsed = candidate_at(raw, folded, 0, len(raw))['number']
    if candidate['number'] not in (parsed, mobile_number(parsed)):
        return {'rank': -1, 'reason': 'Candidate digits disagree with source notation'}
    if re.search('[oOоО]', raw):
        return {'rank': 0.6, 'reason': 'O/О interpreted as zero inside a numeric run; heuristic evidence'}
    if raw != folded or re.search(r'[:,_]|\+\s', raw):
        return {'rank': 0.9, 'reason': 'Decimal digits with supported Unicode or phone punctuation'}
    return {'rank': 0, 'reason': 'Ordinary notation; generic format rule supplies its own weight'}


def contact_context(candidate, original_text, connection, candidates):
    # Local cues stop at the nearest other candidate, preventing evidence borrowing.
    start, end = candidate['start'], candidate['end']
    previous = max((c['end'] for c in candidates if c['end'] <= start), default=0)
    following = min((c['start'] for c in candidates if c['start'] >= end), default=len(original_text))
    before = original_text[max(previous, start-100):start].lower().replace('ё', 'е')
    after = original_text[end:min(following, end+100)].lower().replace('ё', 'е')
    # A new sentence after the candidate can still explicitly revoke that number.
    negative_after = r'(?:это\s+телефон\s+мо(?:ей|его)\s+(?:супруг|муж|жен)|этим\s+номером\s+я\s+уже\s+не\s+пользуюсь)'
    if re.search(negative_after, after):
        return {'rank': -1, 'reason': 'Explicit third-party ownership or revoked number after candidate'}
    # Use the latest ownership cue so “у мужа ..., мой ...” does not reject the latter.
    cues = []
    patterns = [(-1, r'\b(?:у\s+(?:мужа|жены|супруги)|(?:пишите|звоните)\s+(?:супруге|супругу|мужу|жене)|не\s+мой|старый|ошибся|пересылаю\s+сообщение\s+продавца|переслал\s+карточку)\b'),
                (1, r'(?<!не )\b(?:мой|мне|правильно|сейчас\s+звоните)\b')]
    for weight, pattern in patterns:
        for match in re.finditer(pattern, before):
            cues.append((match.start(), weight))
    # Explicit forwarding scope dominates an embedded quotation saying “мой”.
    if re.search(r'пересылаю\s+сообщение\s+продавца|переслал\s+карточку', before):
        return {'rank': -1, 'reason': 'Explicit forwarded third-party contact in text'}
    if cues:
        weight = max(cues)[1]
        return {'rank': weight, 'reason': 'Explicit current/own contact cue' if weight > 0 else
                'Explicit old, incorrect, or third-party contact cue'}
    if re.search(r'\btel:\s*$', before) or re.search(r'https://(?:www\.)?wa\.me/$', before):
        return {'rank': 0.8, 'reason': 'Explicit telephone or WhatsApp contact link'}
    return {'rank': 0, 'reason': 'No explicit ownership or current-contact cue'}


NEW_EXTRACTORS = [
    ('EX03', 'typography_extractor', 'EX03 - Typography', '+'),
    ('EX04', 'russian_mobile_extractor', 'EX04 - RU mobile', '+'),
]
NEW_RULES = [
    ('GEN02', 'Source notation', 'representation_evidence'),
    ('GEN03', 'Non-phone context', 'nonphone_context'),
    ('RU003', 'Russian mobile format', 'russian_mobile_shape'),
    ('RU004', 'Contact context', 'contact_context'),
]
EXTRACTOR_FUNCTIONS = {row[1]: globals()[row[1]] for row in NEW_EXTRACTORS}
RULE_FUNCTIONS = {row[2]: globals()[row[2]] for row in NEW_RULES}
