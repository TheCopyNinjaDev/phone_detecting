"""Negative spans use the existing extractor sign/overlap mechanism."""
import re
from urllib.parse import urlsplit
from ipaddress import IPv6Address
from linkify_it import LinkifyIt

HANDLE = re.compile(r'(?<![\w@])@\S+')
EXPLICIT_URL = re.compile(r'''(?<![\w+.-])(?:[a-zA-Z][a-zA-Z0-9+.-]*:)?//[^\s<>"']+''')
# A conservative Unicode dot-atom fallback for EAI addresses (not mailbox validation).
UNICODE_EMAIL = re.compile(r"(?<![\w.+-])[\w.!#$%&'*+/=?^`{|}~-]+@(?:[^\W_](?:[^\W_]|-)*\.)+[^\W_](?:[^\W_]|-)*(?![\w-])")


def _spans(text, ranges):
    return [{'matched': text[start:end], 'start': start, 'end': end}
            for start, end in sorted(set(ranges))]


def social_handle_extractor(text):
    # Full non-whitespace region, including punctuation, as requested.
    # Do not mistake the @ inside an email address for a handle start.
    return _spans(text, [(match.start(), match.end()) for match in HANDLE.finditer(text)])


def _recognizer(text):
    # LinkifyIt has mutable scan state; keep instances local to concurrent requests.
    parser = LinkifyIt()
    for scheme in set(re.findall(r'(?<![\w+.-])([a-zA-Z][a-zA-Z0-9+.-]*:)//', text)):
        if scheme.lower() not in ('http:', 'https:', 'ftp:'):
            parser.add(scheme.lower(), 'http:')
    return parser


def url_extractor(text):
    # Bare IP matching stays off so numeric phone/date strings do not become URLs.
    ranges = [(match.index, match.last_index) for match in (_recognizer(text).match(text) or [])
              if match.schema != 'mailto:']
    # linkify-it-py 2.2.0 does not recognize bracketed IPv6 hosts.
    for match in EXPLICIT_URL.finditer(text):
        raw = match.group().rstrip('.,;!?')
        while raw.endswith(')') and raw.count(')') > raw.count('('):
            raw = raw[:-1]
        try:
            parsed = urlsplit(raw)
            if '[' not in parsed.netloc:
                continue
            IPv6Address(parsed.hostname)
        except (ValueError, TypeError):
            continue
        ranges.append((match.start(), match.start()+len(raw)))
    return _spans(text, ranges)


def email_extractor(text):
    ranges = [(match.index, match.last_index) for match in (_recognizer(text).match(text) or [])
              if match.schema == 'mailto:']
    for match in UNICODE_EMAIL.finditer(text):
        if match.group().isascii():
            continue
        local, domain = match.group().rsplit('@', 1)
        if local.startswith('.') or local.endswith('.') or '..' in local:
            continue
        if any(label.startswith('-') or label.endswith('-') for label in domain.split('.')):
            continue
        if not any(start <= match.start() and match.end() <= end for start,end in ranges):
            ranges.append((match.start(),match.end()))
    return _spans(text, ranges)


NEGATIVE_EXTRACTORS = [
    ('EX05', 'social_handle_extractor', 'EX05 - Handles', '-'),
    ('EX06', 'url_extractor', 'EX06 - URLs', '-'),
    ('EX07', 'email_extractor', 'EX07 - Emails', '-'),
]
EXTRACTOR_FUNCTIONS = {row[1]: globals()[row[1]] for row in NEGATIVE_EXTRACTORS}
