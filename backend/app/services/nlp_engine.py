"""Deterministic NER, temporal/time-of-day normalization, speaker/header resolution,
event identification, and entity resolution with ambiguity tracking.

Works cleanly offline with zero external data leakage. Automatically leverages
spaCy (en_core_web_sm) when installed, layered with high-precision forensic regex
extractors for dates, times of day, approximate markers, amounts, quantities,
carried items, document references, and speaker metadata.
"""

from dataclasses import dataclass, field
from datetime import datetime
import re
from typing import Dict, List, Optional, Set, Tuple

try:
    import spacy  # type: ignore

    _SPACY_AVAILABLE = True
except Exception:
    spacy = None
    _SPACY_AVAILABLE = False

_SPACY_NLP = None
_SPACY_LOAD_ATTEMPTED = False


def _get_spacy_nlp(model_name: str = "en_core_web_sm"):
    global _SPACY_NLP, _SPACY_LOAD_ATTEMPTED
    if _SPACY_LOAD_ATTEMPTED:
        return _SPACY_NLP
    _SPACY_LOAD_ATTEMPTED = True
    if not _SPACY_AVAILABLE:
        return None
    try:
        _SPACY_NLP = spacy.load(model_name)
    except Exception:
        _SPACY_NLP = None
    return _SPACY_NLP


# ---------------------------------------------------------------------------
# Forensic Patterns
# ---------------------------------------------------------------------------
_DOC_REF_RE = re.compile(
    r"\b(?:INV|INVOICE|WIRE|PO|CONTRACT|CTR|REF|EXHIBIT|EVD|TXN|CHECK|CHK)[\s#:\-]*([A-Z]{0,4}\d[\w\-]{1,16})\b",
    re.IGNORECASE,
)
_EMAIL_RE = re.compile(r"\b[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}\b")
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_MONTH_NAME_DATE_RE = re.compile(
    r"\b(January|February|March|April|May|June|July|August|September|October|November|December|"
    r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b",
    re.IGNORECASE,
)
_DAY_MONTH_DATE_RE = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s+"
    r"(January|February|March|April|May|June|July|August|September|October|November|December|"
    r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?,?\s+(\d{4})\b",
    re.IGNORECASE,
)
_MONTH_YEAR_RE = re.compile(
    r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{4})\b",
    re.IGNORECASE,
)
_TIME_12H_RE = re.compile(
    r"(?:(approximately|approx\.?|around|about|roughly|near)\s+)?"
    r"\b(\d{1,2}):(\d{2})\s*(a\.?m\.?|p\.?m\.?)\b",
    re.IGNORECASE,
)
_TIME_24H_RE = re.compile(
    r"(?:(approximately|approx\.?|around|about|roughly|near)\s+)?"
    r"\b([01]?\d|2[0-3]):([0-5]\d)\b(?!\s*(?:a\.?m\.?|p\.?m\.?))",
    re.IGNORECASE,
)
_MONEY_RE = re.compile(
    r"(?:([$€£])\s*([\d,]+(?:\.\d{1,2})?))|"
    r"\b(USD|EUR|GBP|INR)\s*([\d,]+(?:\.\d{1,2})?)\b",
    re.IGNORECASE,
)
_QUANTITY_RE = re.compile(
    r"\b([\d,]+(?:\.\d+)?)\s*(units?|items?|hours?|days?|weeks?|months?|servers?|laptops?|invoices?|batches?|tons?|kg|percent|%)\b",
    re.IGNORECASE,
)
# Case-sensitive numbered facility rooms/suites (prevents matching "building at" / "office at"!)
_ROOM_LOC_RE = re.compile(
    r"\b((?:Room|Suite|Floor|Building|Office|Warehouse|Site|Branch|Bay)\s+[A-Z0-9][A-Z0-9\-]*)\b"
)
# Known forensic facility phrases
_NAMED_LOC_RE = re.compile(
    r"\b(administration building|finance department|accounts department|finance desk|"
    r"locked records cabinet|records cabinet|main entrance|reception desk|"
    r"server room|loading dock|mail room|security desk)\b",
    re.IGNORECASE,
)
_CITY_LOC_RE = re.compile(
    r"\b(?:in|at|from|to)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)(?=[.,;\s]|$)"
)
_PERSON_TITLE_RE = re.compile(
    r"\b(?:Mr\.|Ms\.|Mrs\.|Dr\.|Director|Manager|CFO|CEO|VP|Auditor|Witness|Custodian|employee)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\b"
)
_FULL_NAME_RE = re.compile(r"\b([A-Z][a-z]{2,}\s+[A-Z][a-z]{2,})\b")
_ORG_SUFFIX_RE = re.compile(
    r"\b([A-Z][A-Za-z0-9&'\-]+(?:\s+[A-Z][A-Za-z0-9&'\-]+){0,3}\s+"
    r"(?:Corp\.?|Corporation|Inc\.?|LLC|Ltd\.?|LLP|Supply|Systems|Logistics|Holdings|Group|Bank|Partners|Associates|Forensics|Legal|Services|Solutions))\b"
)
_CARRIED_ITEM_RE = re.compile(
    r"\b((?:black|brown|blue|grey|gray|red|leather|office|company|financial|confidential)\s+"
    r"(?:backpack|bag|folder|briefcase|envelope|documents?|records?|binder|ledger)|"
    r"vendor ledger|confidential vendor ledger|office folder|backpack)\b",
    re.IGNORECASE,
)

# Header metadata line patterns (never treated as standalone event claims!)
_HEADER_LINE_RE = re.compile(
    r"^(Document\s*ID|Doc\s*ID|Evidence\s*ID|Date|Report\s*Date|Person|Witness|Prepared\s*by|"
    r"Author|Role|Title|Source|Department|Location|Case\s*Number|Subject)\s*:\s*(.+)$",
    re.IGNORECASE,
)

_NON_PERSON_BIGRAMS = {
    "page one", "page two", "page three", "exhibit one", "exhibit two",
    "section one", "section two", "wire transfer", "purchase order",
    "northstar supply", "northstar logistics", "acme corp",
    "audit report", "interview summary", "final report",
    "confidential memo", "witness statement", "email log", "bank statement",
    "board meeting", "room b", "united states", "new york", "san francisco",
    "los angeles", "hong kong", "status report", "internal audit",
    "invoice summary", "project alpha", "vendor invoice", "quarterly review",
    "payment confirmation", "expense report", "compliance review",
    "main entrance", "finance executive", "accounts manager", "security guard",
    "security supervisor", "cctv review", "cctv footage", "cctv observation",
    "inventory discovery", "inventory check", "records cabinet", "vendor ledger",
    "office folder", "black backpack", "brown folder", "document id",
    "prepared by", "administration building", "finance department",
    "accounts department", "finance desk", "access register", "access card",
}

_NON_CITY_WORDS = {
    "January", "February", "March", "April", "May", "June", "July", "August",
    "September", "October", "November", "December", "Monday", "Tuesday",
    "Wednesday", "Thursday", "Friday", "Saturday", "Sunday", "Page", "Section",
    "Exhibit", "Room", "Invoice", "Wire", "Contract", "Total", "Amount",
    "Approved", "Denied", "Pending", "The", "This", "That", "Their", "His", "Her",
    "Office", "Warehouse", "Building", "Suite", "Floor", "Email", "Report",
    "Summary", "Department", "Document", "Main", "Finance", "Accounts", "Security",
    "Inventory", "Administration", "Access", "Records",
}

_MONTH_MAP = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

_SYMBOL_CURRENCY = {"$": "USD", "€": "EUR", "£": "GBP"}

_EVENT_KEYWORDS: List[Tuple[str, Tuple[str, ...]]] = [
    ("payment_transfer", ("wire", "wire transfer", "wired", "paid", "payment", "transferred", "remitted", "disbursed", "settlement")),
    ("invoice_issuance", ("invoice", "billed", "billing", "charged", "receipt", "po ", "purchase order")),
    ("approval", ("approved", "authorized", "signed off", "permission", "rejected", "denied", "disapproved", "never approved", "did not approve")),
    ("cabinet_access", ("cabinet was opened", "opened the cabinet", "access register", "locked records cabinet", "access card")),
    ("missing_item", ("was missing", "noticed that the", "missing from")),
    ("building_entry", ("entered", "arrived at")),
    ("building_exit", ("exited", "left the building", "left the office", "leave the building")),
    ("presence_sighting", ("saw ", "working at the", "worked in the")),
    ("meeting", ("meeting", "met with", "conference", "interview", "briefing", "attended", "convened")),
    ("delivery", ("delivered", "shipped", "shipment", "received goods", "dispatched")),
    ("contract_signing", ("contract", "signed", "agreement", "executed", "terminated", "amendment")),
    ("communication", ("emailed", "email", "called", "phone", "texted", "sent a message", "informed", "notified", "discussed")),
]

_UNCERTAINTY_MARKERS = (
    "approximately", "approx", "roughly", "around", "about", "believed",
    "believe", "might", "may have", "could have", "possibly", "perhaps",
    "i recall", "as far as i recall", "allegedly", "reportedly", "estimated",
    "uncertain", "not sure", "unclear", "does not clearly show",
    "does not identify", "seems to", "appears to", "assumed",
    "likely", "probably", "rumored", "hearsay",
)

# True factual negation markers (excludes epistemic unawareness & limitations!)
_EPISTEMIC_UNAWARE_RE = re.compile(
    r"\b(?:was not aware|were not aware|not aware|unaware|did not know|didn't know|no knowledge)\b",
    re.IGNORECASE,
)
_LIMITATION_RE = re.compile(
    r"\b(?:does not clearly show|cannot identify|does not identify|not clearly visible|"
    r"no forced[- ]entry|no visitor entry|unidentified|unknown)\b",
    re.IGNORECASE,
)
_NEGATIVE_OBS_RE = re.compile(
    r"\b(?:did not see|didn't see|never saw|no return|not observed)\b",
    re.IGNORECASE,
)
_NEGATION_MARKERS = (
    "never", "did not", "didn't", "does not", "doesn't", "was not", "wasn't",
    "were not", "weren't", "had not", "hadn't", "not approved", "not authorized",
    "denied", "refused", "rejected", "cancelled", "canceled", "disavowed",
    "no payment", "no wire", "no meeting", "no invoice", "zero", "false",
)


@dataclass(frozen=True)
class DocumentMetadata:
    doc_ref: Optional[str] = None
    report_date: Optional[str] = None
    primary_event_date: Optional[str] = None
    speaker_name: Optional[str] = None
    speaker_role: Optional[str] = None
    source_label: Optional[str] = None
    default_location: Optional[str] = None
    department: Optional[str] = None


@dataclass(frozen=True)
class NormalizedDate:
    raw: str
    iso: str
    precision: str


@dataclass(frozen=True)
class NormalizedTime:
    raw: str
    hhmm_24h: str  # e.g., "09:03", "16:30"
    minutes_since_midnight: int
    approximate: bool


@dataclass(frozen=True)
class NormalizedQuantity:
    raw: str
    value: float
    unit: str
    kind: str


@dataclass(frozen=True)
class EntityMention:
    text: str
    entity_type: str  # PERSON | ORG | LOC | DOC_REF | EMAIL | DATE | TIME | MONEY | QUANTITY


@dataclass
class ResolvedEntityCluster:
    canonical_name: str
    entity_type: str
    aliases: List[str] = field(default_factory=list)
    mention_count: int = 0
    document_ids: Set[str] = field(default_factory=set)
    page_refs: Set[str] = field(default_factory=set)
    ambiguous: bool = False
    ambiguity_note: Optional[str] = None


def is_header_line(sentence: str) -> bool:
    return bool(_HEADER_LINE_RE.match(sentence.strip()))


def extract_document_metadata(full_text: str) -> DocumentMetadata:
    """Parse structured header fields and primary narrative event date from a document."""
    doc_ref = None
    report_date = None
    speaker_name = None
    speaker_role = None
    source_label = None
    default_location = None
    department = None
    body_lines: List[str] = []

    for line in full_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        m = _HEADER_LINE_RE.match(stripped)
        if m:
            key = re.sub(r"\s+", " ", m.group(1).lower()).strip()
            val = m.group(2).strip()
            if key in ("document id", "doc id", "evidence id"):
                doc_ref = val.upper()
            elif key in ("date", "report date"):
                ds = extract_dates(val)
                report_date = ds[0].iso if ds else val
            elif key in ("person", "witness", "prepared by", "author"):
                speaker_name = val
            elif key in ("role", "title"):
                speaker_role = val
            elif key == "source":
                source_label = val
            elif key == "location":
                default_location = val
            elif key == "department":
                department = val
        else:
            body_lines.append(stripped)

    # Identify primary event date from body text (separate from report header date!)
    body_dates = [d.iso for d in extract_dates("\n".join(body_lines)) if d.precision == "day"]
    primary_event_date: Optional[str] = None
    if body_dates:
        # Pick the most frequently cited day date in the narrative body
        counts: Dict[str, int] = {}
        for iso in body_dates:
            counts[iso] = counts.get(iso, 0) + 1
        primary_event_date = max(counts.items(), key=lambda kv: (kv[1], kv[0]))[0]
    else:
        primary_event_date = report_date

    return DocumentMetadata(
        doc_ref=doc_ref,
        report_date=report_date,
        primary_event_date=primary_event_date,
        speaker_name=speaker_name,
        speaker_role=speaker_role,
        source_label=source_label,
        default_location=default_location,
        department=department,
    )


def split_sentences(text: str) -> List[Tuple[str, int, int]]:
    """Split text into sentences while retaining exact (start_char, end_char) offsets."""
    results: List[Tuple[str, int, int]] = []
    pattern = re.compile(r"[^.!?\n]+(?:[.!?]+|\n|$)")
    for match in pattern.finditer(text):
        raw = match.group(0)
        stripped = raw.strip()
        if len(stripped) < 12:
            continue
        start = match.start() + (len(raw) - len(raw.lstrip()))
        end = start + len(stripped)
        results.append((stripped, start, end))
    return results


def extract_dates(text: str) -> List[NormalizedDate]:
    found: List[NormalizedDate] = []
    seen_spans: Set[str] = set()

    for m in _ISO_DATE_RE.finditer(text):
        raw = m.group(1)
        try:
            dt = datetime.strptime(raw, "%Y-%m-%d")
            found.append(NormalizedDate(raw=raw, iso=dt.strftime("%Y-%m-%d"), precision="day"))
            seen_spans.add(raw.lower())
        except ValueError:
            continue

    for m in _MONTH_NAME_DATE_RE.finditer(text):
        month_s, day_s, year_s = m.group(1), m.group(2), m.group(3)
        month = _MONTH_MAP.get(month_s.lower().rstrip("."))
        if month:
            try:
                dt = datetime(int(year_s), month, int(day_s))
                raw = m.group(0)
                found.append(NormalizedDate(raw=raw, iso=dt.strftime("%Y-%m-%d"), precision="day"))
                seen_spans.add(raw.lower())
            except ValueError:
                continue

    for m in _DAY_MONTH_DATE_RE.finditer(text):
        day_s, month_s, year_s = m.group(1), m.group(2), m.group(3)
        month = _MONTH_MAP.get(month_s.lower().rstrip("."))
        if month:
            try:
                dt = datetime(int(year_s), month, int(day_s))
                raw = m.group(0)
                found.append(NormalizedDate(raw=raw, iso=dt.strftime("%Y-%m-%d"), precision="day"))
                seen_spans.add(raw.lower())
            except ValueError:
                continue

    for m in _MONTH_YEAR_RE.finditer(text):
        raw = m.group(0)
        if any(raw.lower() in s for s in seen_spans):
            continue
        month = _MONTH_MAP.get(m.group(1).lower())
        if month:
            found.append(NormalizedDate(raw=raw, iso=f"{int(m.group(2)):04d}-{month:02d}", precision="month"))

    return found


def extract_times(text: str) -> List[NormalizedTime]:
    """Extract times of day and preserve approximate vs exact markers."""
    results: List[NormalizedTime] = []
    seen_minutes: Set[int] = set()

    for m in _TIME_12H_RE.finditer(text):
        approx = bool(m.group(1))
        hour = int(m.group(2))
        minute = int(m.group(3))
        mer = m.group(4).lower().replace(".", "")
        if hour < 1 or hour > 12 or minute < 0 or minute > 59:
            continue
        if mer == "am":
            h24 = 0 if hour == 12 else hour
        else:
            h24 = 12 if hour == 12 else hour + 12
        mins = h24 * 60 + minute
        if mins not in seen_minutes:
            seen_minutes.add(mins)
            results.append(
                NormalizedTime(
                    raw=m.group(0).strip(),
                    hhmm_24h=f"{h24:02d}:{minute:02d}",
                    minutes_since_midnight=mins,
                    approximate=approx,
                )
            )

    for m in _TIME_24H_RE.finditer(text):
        approx = bool(m.group(1))
        h24 = int(m.group(2))
        minute = int(m.group(3))
        mins = h24 * 60 + minute
        if mins not in seen_minutes:
            seen_minutes.add(mins)
            results.append(
                NormalizedTime(
                    raw=m.group(0).strip(),
                    hhmm_24h=f"{h24:02d}:{minute:02d}",
                    minutes_since_midnight=mins,
                    approximate=approx,
                )
            )

    return results


def extract_quantities(text: str) -> List[NormalizedQuantity]:
    results: List[NormalizedQuantity] = []
    for m in _MONEY_RE.finditer(text):
        if m.group(1):
            unit = _SYMBOL_CURRENCY.get(m.group(1), m.group(1))
            val_str = m.group(2)
        else:
            unit = m.group(3).upper()
            val_str = m.group(4)
        try:
            val = float(val_str.replace(",", ""))
        except ValueError:
            continue
        results.append(NormalizedQuantity(raw=m.group(0).strip(), value=val, unit=unit, kind="money"))

    for m in _QUANTITY_RE.finditer(text):
        val_str = m.group(1).replace(",", "")
        unit_raw = m.group(2).lower()
        unit = unit_raw.rstrip("s") if unit_raw not in {"%", "kg"} else unit_raw
        if unit == "percent":
            unit = "%"
        try:
            val = float(val_str)
        except ValueError:
            continue
        results.append(NormalizedQuantity(raw=m.group(0).strip(), value=val, unit=unit, kind="quantity"))

    return results


def extract_carried_items(text: str) -> List[str]:
    items: List[str] = []
    seen: Set[str] = set()
    for m in _CARRIED_ITEM_RE.finditer(text):
        val = re.sub(r"\s+", " ", m.group(1).lower()).strip()
        if val not in seen:
            seen.add(val)
            items.append(val)
    return items


def extract_doc_refs(text: str) -> List[str]:
    refs: List[str] = []
    for m in _DOC_REF_RE.finditer(text):
        prefix_match = m.group(0).split()[0].split("#")[0].split("-")[0].split(":")[0].upper()
        if prefix_match.startswith("INVOICE"):
            prefix = "INV"
        elif prefix_match.startswith("CONTRACT"):
            prefix = "CTR"
        elif prefix_match.startswith("CHECK"):
            prefix = "CHK"
        else:
            prefix = prefix_match
        token = f"{prefix}-{m.group(1).upper().lstrip('-')}"
        if token not in refs:
            refs.append(token)
    return refs


def extract_locations(text: str) -> List[str]:
    locs: List[str] = []
    seen: Set[str] = set()

    def _add(val: str) -> None:
        cleaned = val.strip(" .,;:")
        low = cleaned.lower()
        if cleaned and low not in seen:
            seen.add(low)
            locs.append(cleaned)

    for m in _NAMED_LOC_RE.finditer(text):
        _add(m.group(1))
    for m in _ROOM_LOC_RE.finditer(text):
        _add(m.group(1))
    for m in _CITY_LOC_RE.finditer(text):
        cand = m.group(1).strip()
        first_word = cand.split()[0]
        if first_word not in _NON_CITY_WORDS and len(cand) >= 3:
            _add(cand)
    return locs


def extract_entities(text: str, spacy_model: str = "en_core_web_sm") -> List[EntityMention]:
    """Extract PERSON, ORG, LOC, DOC_REF, EMAIL, DATE, TIME, MONEY, and QUANTITY mentions."""
    mentions: List[EntityMention] = []
    seen: Set[Tuple[str, str]] = set()

    def _add(ent_text: str, ent_type: str) -> None:
        cleaned = ent_text.strip(" .,;:")
        if not cleaned:
            return
        key = (cleaned.lower(), ent_type)
        if key not in seen:
            seen.add(key)
            mentions.append(EntityMention(text=cleaned, entity_type=ent_type))

    # Optional spaCy layer
    nlp = _get_spacy_nlp(spacy_model)
    if nlp is not None:
        doc = nlp(text)
        for ent in doc.ents:
            if ent.label_ in ("PERSON", "ORG"):
                if ent.text.lower().strip() not in _NON_PERSON_BIGRAMS:
                    _add(ent.text, ent.label_)
            elif ent.label_ in ("GPE", "LOC", "FAC"):
                _add(ent.text, "LOC")

    # Deterministic high-precision layers
    for ref in extract_doc_refs(text):
        _add(ref, "DOC_REF")
    for m in _EMAIL_RE.finditer(text):
        _add(m.group(0), "EMAIL")
    for d in extract_dates(text):
        _add(d.raw, "DATE")
    for t in extract_times(text):
        _add(t.raw, "TIME")
    for q in extract_quantities(text):
        _add(q.raw, "MONEY" if q.kind == "money" else "QUANTITY")
    for m in _ORG_SUFFIX_RE.finditer(text):
        _add(m.group(1), "ORG")
    for loc in extract_locations(text):
        _add(loc, "LOC")
    for m in _PERSON_TITLE_RE.finditer(text):
        cand = m.group(1).strip()
        if cand.lower() not in _NON_PERSON_BIGRAMS:
            _add(cand, "PERSON")

    org_lowers = {m.text.lower() for m in mentions if m.entity_type == "ORG"}
    loc_lowers = {m.text.lower() for m in mentions if m.entity_type == "LOC"}
    for m in _FULL_NAME_RE.finditer(text):
        cand = m.group(1).strip()
        low = cand.lower()
        if low in _NON_PERSON_BIGRAMS or low in org_lowers or low in loc_lowers:
            continue
        if any(cand in o for o in [x.text for x in mentions if x.entity_type == "ORG"]):
            continue
        first_word = cand.split()[0]
        if first_word in _NON_CITY_WORDS or first_word.lower() in _MONTH_MAP:
            continue
        if first_word in {
            "Page", "Exhibit", "Section", "Wire", "Invoice", "Purchase", "Room",
            "Contract", "Custodian", "Witness", "Director", "Manager", "Prepared",
            "Document", "Report", "Person", "Role", "Source", "Department", "Location",
            "Cctv", "During", "After", "Before",
        }:
            continue
        _add(cand, "PERSON")

    return mentions


def identify_event_type(sentence: str) -> str:
    low = sentence.lower()
    if _EPISTEMIC_UNAWARE_RE.search(low):
        return "knowledge_statement"
    if _LIMITATION_RE.search(low):
        return "evidence_limitation"
    if _NEGATIVE_OBS_RE.search(low):
        return "negative_observation"
    for event_type, keywords in _EVENT_KEYWORDS:
        if any(kw in low for kw in keywords):
            return event_type
    return "statement_claim"


def detect_uncertainty(sentence: str) -> Tuple[str, List[str]]:
    """Return ('approximate' | 'limitation' | 'negative_observation' | 'hedged' | 'stated', markers)."""
    low = sentence.lower()
    if _LIMITATION_RE.search(low):
        return "limitation", ["limitation_or_unidentified"]
    if _NEGATIVE_OBS_RE.search(low):
        return "negative_observation", ["negative_observation"]
    matched = [m for m in _UNCERTAINTY_MARKERS if m in low]
    if any(m in ("approximately", "approx", "roughly", "around", "about") for m in matched):
        return "approximate", matched
    return ("hedged" if matched else "stated"), matched


def detect_negation(sentence: str) -> bool:
    """Detect true factual negation while EXCLUDING unawareness & evidence limitations."""
    low = sentence.lower()
    if _EPISTEMIC_UNAWARE_RE.search(low) or _LIMITATION_RE.search(low) or _NEGATIVE_OBS_RE.search(low):
        return False
    return any(re.search(rf"\b{re.escape(marker)}\b", low) for marker in _NEGATION_MARKERS)


def resolve_entities(
    raw_mentions: List[Tuple[EntityMention, str, int]],
) -> Tuple[List[ResolvedEntityCluster], Dict[str, str], Set[str]]:
    """Resolve entity mentions across a case with explicit ambiguity handling."""
    by_type_full: Dict[str, Dict[str, ResolvedEntityCluster]] = {}
    for mention, doc_id, page_num in raw_mentions:
        etype = mention.entity_type
        if etype in ("DATE", "TIME", "MONEY", "QUANTITY"):
            continue
        by_type_full.setdefault(etype, {})
        key = mention.text.lower().strip()
        if key not in by_type_full[etype]:
            by_type_full[etype][key] = ResolvedEntityCluster(
                canonical_name=mention.text.strip(),
                entity_type=etype,
                aliases=[mention.text.strip()],
                mention_count=0,
            )
        cluster = by_type_full[etype][key]
        cluster.mention_count += 1
        cluster.document_ids.add(doc_id)
        cluster.page_refs.add(f"{doc_id}:p{page_num}")

    person_clusters = by_type_full.get("PERSON", {})
    # Exclude initialed forms (e.g. "m. rostova") from being treated as full-name candidates
    full_names = [
        k for k in person_clusters
        if len(k.split()) >= 2 and len(k.split()[0].rstrip(".")) > 1
    ]
    surname_index: Dict[str, List[str]] = {}
    for fn in full_names:
        last = fn.split()[-1]
        surname_index.setdefault(last, []).append(fn)

    alias_to_canonical: Dict[str, str] = {}
    ambiguous_aliases: Set[str] = set()
    to_remove: Set[str] = set()

    for key, cluster in list(person_clusters.items()):
        parts = key.split()
        if len(parts) == 1:
            candidates = surname_index.get(parts[0], [])
            if len(candidates) == 1:
                target = person_clusters[candidates[0]]
                target.aliases.extend(a for a in cluster.aliases if a not in target.aliases)
                target.mention_count += cluster.mention_count
                target.document_ids |= cluster.document_ids
                target.page_refs |= cluster.page_refs
                alias_to_canonical[key] = target.canonical_name
                to_remove.add(key)
            elif len(candidates) > 1:
                cluster.ambiguous = True
                cand_names = [person_clusters[c].canonical_name for c in candidates]
                cluster.ambiguity_note = (
                    f"Ambiguous person reference '{cluster.canonical_name}' could refer to: "
                    f"{', '.join(cand_names)}. Manual review required."
                )
                ambiguous_aliases.add(key)
        elif len(parts) == 2 and len(parts[0].rstrip(".")) == 1:
            initial = parts[0].rstrip(".")
            last = parts[1]
            matches = [fn for fn in surname_index.get(last, []) if fn.startswith(initial)]
            if len(matches) == 1:
                target = person_clusters[matches[0]]
                target.aliases.extend(a for a in cluster.aliases if a not in target.aliases)
                target.mention_count += cluster.mention_count
                target.document_ids |= cluster.document_ids
                target.page_refs |= cluster.page_refs
                alias_to_canonical[key] = target.canonical_name
                to_remove.add(key)
            elif len(matches) > 1:
                cluster.ambiguous = True
                cand_names = [person_clusters[c].canonical_name for c in matches]
                cluster.ambiguity_note = (
                    f"Ambiguous initialed name '{cluster.canonical_name}' matches multiple entities: "
                    f"{', '.join(cand_names)}."
                )
                ambiguous_aliases.add(key)

    for key in to_remove:
        person_clusters.pop(key, None)

    all_clusters: List[ResolvedEntityCluster] = []
    for _etype, mapping in by_type_full.items():
        for key, cluster in mapping.items():
            alias_to_canonical.setdefault(key, cluster.canonical_name)
            all_clusters.append(cluster)

    all_clusters.sort(key=lambda c: (-int(c.ambiguous), -c.mention_count, c.canonical_name))
    return all_clusters, alias_to_canonical, ambiguous_aliases
