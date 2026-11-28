"""Frozen, deliberately restricted scheduling English for contract84.

The public functions accept text and retained names, never evaluator identities,
numeric answers, aliases, or a dependency graph. Entire clauses must match the
declared grammar. This is a controlled-language frontend, not general NLU.
"""
from __future__ import annotations

import json
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass

MAX_SOURCE_BYTES = 384
MAX_QUESTION_BYTES = 192
MIN_NAME_BYTES = 2
MAX_NAME_BYTES = 48
MAX_START_MINUTE = 1439
MAX_PREPARATION_MINUTES = 180
LANGUAGE_VERSION = "scheduling-english-v1"


class LanguageRefusal(ValueError):
    """An explicit unsupported, invalid, unknown, or ambiguous input result."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class ParsedNote:
    kind: str
    entity_key: str
    display_name: str
    start: int
    preparation_minutes: int | None
    expected_old: int | None


@dataclass(frozen=True)
class ParsedQuery:
    entity_key: str
    field: str


# Names are replaced only after exactly one literal double-quoted name has been
# validated. Semantic words inside the name never act as grammar instructions.
_EVENT = "@event@"
_TIME = r"[0-9]{2}:[0-9]{2}"
_DURATION = r"-?[0-9]{1,4}"
_PREP = r"(?:preparation|prep|getting ready)"
_END = r"[.!]?"
_OBSERVATION_PATTERNS = (
    rf"(?:notice: )?{_EVENT} (?:starts|begins) at (?P<start>{_TIME}); "
    rf"{_PREP} (?:takes|requires) (?P<prep>{_DURATION}) minutes{_END}",
    rf"(?:notice: )?(?:the )?start(?: time)? for {_EVENT} is (?P<start>{_TIME}); "
    rf"allow (?P<prep>{_DURATION}) minutes (?:of|for) {_PREP}{_END}",
    rf"(?:notice: )?for {_EVENT}, (?:the )?start(?: time)? is (?P<start>{_TIME}) "
    rf"and {_PREP} (?:takes|requires) (?P<prep>{_DURATION}) minutes{_END}",
)
_CORRECTION_PATTERNS = (
    rf"correction for {_EVENT}: (?:the )?(?:previous|old|earlier) start(?: time)? "
    rf"(?:of )?(?P<old>{_TIME}) was (?:wrong|incorrect); "
    rf"use (?P<start>{_TIME}) instead{_END}",
    rf"(?:correction: )?for {_EVENT}, (?:the )?(?:previous|old|earlier) "
    rf"start(?: time)? (?:of )?(?P<old>{_TIME}) was (?:wrong|incorrect); "
    rf"(?:the )?(?:correct|corrected) start(?: time)? is (?P<start>{_TIME}){_END}",
    rf"correction: {_EVENT} (?:starts|begins) at (?P<start>{_TIME}), "
    rf"not (?P<old>{_TIME}); (?:the )?(?:previous|old|earlier) "
    rf"start(?: time)? was (?:wrong|incorrect){_END}",
)

# Components are shared across multiple word orders. The evaluation may test
# new compositions of these fixed components, but not claim an unseen lexicon.
_WHEN = r"(?:when|what time|at what time)"
_START = r"(?:start|begin)"
_STARTS = r"(?:starts|begins)"
_READY = r"(?:preparing|getting ready)"
_ASK = r"(?:what is|what's|tell me|give me)"
_ASK_PAST = r"(?:what was|what is|tell me|give me)"
_HISTORICAL = r"(?:original|initial|first announced|originally announced)"
_CURRENT_NOUN = r"(?:the )?(?:current )?start(?: time)?"
_READY_NOUN = rf"(?:the )?(?:preparation start(?: time)?|time to {_START} {_READY})"
_ORIGINAL_NOUN = rf"(?:the )?{_HISTORICAL} start(?: time)?"
_PREFIXES = (
    "could you please tell me ", "can you please tell me ",
    "could you tell me ", "can you tell me ",
    "i would like to know ", "please ", "",
)
_QUESTION_PATTERNS = {
    "current_start": (
        rf"{_WHEN} (?:does|will) {_EVENT} {_START}(?: now)?",
        rf"{_WHEN} {_EVENT} {_STARTS}(?: now)?",
        rf"{_WHEN} is {_EVENT} (?:scheduled|due) to {_START}",
        rf"{_ASK} {_CURRENT_NOUN} (?:for|of) {_EVENT}",
        rf"(?:for|regarding) {_EVENT}, {_WHEN} (?:does|will) it {_START}(?: now)?",
        rf"(?:for|regarding) {_EVENT}, {_ASK} {_CURRENT_NOUN}",
    ),
    "preparation_start": (
        rf"{_WHEN} (?:should|must|do) i {_START} {_READY} for {_EVENT}",
        rf"{_WHEN} i (?:should|must) {_START} {_READY} for {_EVENT}",
        rf"{_ASK} {_READY_NOUN} for {_EVENT}",
        rf"(?:for|regarding) {_EVENT}, {_WHEN} (?:should|must|do) i {_START} {_READY}",
        rf"(?:for|regarding) {_EVENT}, {_ASK} {_READY_NOUN}",
    ),
    "original_start": (
        rf"{_WHEN} was {_EVENT} (?:originally|initially|first) "
        rf"(?:scheduled|announced) to {_START}",
        rf"{_ASK_PAST} {_ORIGINAL_NOUN} (?:for|of) {_EVENT}",
        rf"{_ASK_PAST} (?:the )?start(?: time)? (?:in|on) "
        rf"(?:the )?(?:original|initial|first) notice (?:for|of) {_EVENT}",
        rf"(?:for|regarding) {_EVENT}, {_ASK_PAST} {_ORIGINAL_NOUN}",
    ),
}


def frontend_rule_bytes() -> bytes:
    """Canonical retained rule material for the wrapper's logical byte charge.

    This counts the grammar/limits once, rather than only its version name.
    Interpreter/code allocations and compiled-regex overhead belong to the
    separately reported process-memory measurement, not to serialized payload.
    """
    return json.dumps(
        {
            "version": LANGUAGE_VERSION,
            "limits": [MAX_SOURCE_BYTES, MAX_QUESTION_BYTES, MIN_NAME_BYTES,
                       MAX_NAME_BYTES, MAX_START_MINUTE, MAX_PREPARATION_MINUTES],
            "observation_patterns": _OBSERVATION_PATTERNS,
            "correction_patterns": _CORRECTION_PATTERNS,
            "question_patterns": _QUESTION_PATTERNS,
            "question_prefixes": _PREFIXES,
            "normalization": "printable ASCII; one quoted name; casefold and space collapse",
            "query_termination": "optional single ? or .",
            "identity": "normalized text name, no aliases, one local day",
            "numeric_semantics": "HH:MM in 00:00..23:59; prep integer0..180; start-prep>=0",
        }, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
    ).encode("ascii")


def _text(value: str, byte_limit: int) -> str:
    if type(value) is not str:
        raise LanguageRefusal("invalid_text_type")
    try:
        raw = value.encode("utf-8")
    except UnicodeEncodeError as error:
        raise LanguageRefusal("invalid_text_encoding") from error
    if len(raw) > byte_limit:
        raise LanguageRefusal("text_too_long")
    if not value.isascii():
        raise LanguageRefusal("non_ascii_text")
    if any(ord(char) < 32 or ord(char) > 126 for char in value):
        raise LanguageRefusal("control_character")
    return value


def normalize_name(name: str) -> str:
    """Canonical identity derived from the actually observed quoted name."""
    if type(name) is not str or not name.isascii():
        raise LanguageRefusal("invalid_name")
    if not MIN_NAME_BYTES <= len(name.encode("ascii")) <= MAX_NAME_BYTES:
        raise LanguageRefusal("invalid_name")
    if any(ord(char) < 32 or ord(char) > 126 or char == '"' for char in name):
        raise LanguageRefusal("invalid_name")
    normalized = " ".join(name.split()).casefold()
    if not MIN_NAME_BYTES <= len(normalized) <= MAX_NAME_BYTES:
        raise LanguageRefusal("invalid_name")
    return normalized


def _extract(text: str, limit: int) -> tuple[str, str, str]:
    value = _text(text, limit)
    if value.count('"') != 2:
        raise LanguageRefusal("entity_count")
    left = value.index('"')
    right = value.index('"', left + 1)
    name = value[left + 1:right]
    key = normalize_name(name)
    display = " ".join(name.split())
    clause = " ".join((value[:left] + _EVENT + value[right + 1:]).split()).casefold()
    return clause, key, display


def _minute(text: str) -> int:
    hour, minute = (int(part) for part in text.split(":"))
    if hour > 23 or minute > 59:
        raise LanguageRefusal("invalid_time")
    return hour * 60 + minute


def parse_note(text: str) -> ParsedNote:
    """Parse one complete observation or explicit error correction atomically.

    An observation supplies both start and preparation offset. A correction
    supplies only expected old start and corrected start. The memory wrapper
    must validate the retained support and nonnegative corrected preparation
    time before committing a correction; the parser has no retained values.
    """
    clause, key, display = _extract(text, MAX_SOURCE_BYTES)
    matches = []
    for kind, patterns in (("observation", _OBSERVATION_PATTERNS),
                           ("correction", _CORRECTION_PATTERNS)):
        for pattern in patterns:
            match = re.fullmatch(pattern, clause)
            if match is not None:
                matches.append((kind, match.groupdict()))
    if len(matches) != 1:
        raise LanguageRefusal("ambiguous_note" if matches else "unsupported_note")
    kind, fields = matches[0]
    start = _minute(fields["start"])
    if kind == "observation":
        prep = int(fields["prep"])
        if not 0 <= prep <= MAX_PREPARATION_MINUTES:
            raise LanguageRefusal("invalid_preparation")
        if start < prep:
            raise LanguageRefusal("negative_preparation_start")
        return ParsedNote(kind, key, display, start, prep, None)
    return ParsedNote(kind, key, display, start, None, _minute(fields["old"]))


def resolve_question(text: str, catalog_names: Collection[str]) -> ParsedQuery:
    """Resolve one supported intent against only currently retained text names.

    A catalog contains strings, not objects with hidden values. Ambiguous catalog
    entries are refused rather than selecting the first match. No source value
    or expected identity is accepted by this API.
    """
    clause, key, _ = _extract(text, MAX_QUESTION_BYTES)
    if clause.endswith(("?", ".")):
        clause = clause[:-1]
    intents = set()
    for prefix in _PREFIXES:
        if clause.startswith(prefix):
            body = clause[len(prefix):]
            for field, patterns in _QUESTION_PATTERNS.items():
                if any(re.fullmatch(pattern, body) is not None for pattern in patterns):
                    intents.add(field)
    if len(intents) != 1:
        raise LanguageRefusal("ambiguous_question" if intents else "unsupported_question")
    if (not isinstance(catalog_names, Collection)
            or isinstance(catalog_names, (str, bytes, bytearray, Mapping))):
        raise LanguageRefusal("invalid_catalog")
    matches = 0
    for name in catalog_names:
        try:
            candidate = normalize_name(name)
        except LanguageRefusal as error:
            raise LanguageRefusal("invalid_catalog") from error
        if candidate == key:
            matches += 1
    if matches == 0:
        raise LanguageRefusal("unknown_entity")
    if matches != 1:
        raise LanguageRefusal("ambiguous_entity")
    return ParsedQuery(key, next(iter(intents)))
