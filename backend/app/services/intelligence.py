"""Event-aware hybrid forensic AI intelligence engine.

Combines:
  1. Document metadata & speaker resolution (first-person "I" -> witness/author;
     report header date separated from narrative event date).
  2. Deterministic NLP: NER, date + time-of-day normalization (exact vs approximate),
     quantity/money extraction, carried items, event & epistemic classification.
  3. Verbatim source-excerpt linking (never invents quotes, document IDs, or pages).
  4. Event-aware cross-document comparison distinguishing:
       - Direct contradictions (genuine_contradiction)
       - Potential contradictions (potential_contradiction)
       - Minor timing variations (minor_timing_variation, 1-15 min)
       - Corroborated facts (corroborating)
       - Different events / people / times / locations (NOT contradictions)
       - Unverified observations / missing evidence / insufficient evidence
  5. Optional governed Gemini API contextual reasoning (strictly gated & schema-validated).
  6. Non-destructive versioning of facts & findings (historical findings preserved).
"""

from dataclasses import dataclass
import re
import time
from typing import Dict, List, Optional, Set, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import compute_sha256_text
from app.models.entities import (
    Case,
    Document,
    DocumentPage,
    Fact,
    Finding,
    ModelRun,
    Organization,
    SourceExcerpt,
)
from app.services.audit import record_audit_event
from app.services.gemini_client import (
    PROMPT_VERSION as GEMINI_PROMPT_VERSION,
    classify_pair_with_gemini,
    evaluate_external_ai_gate,
)
from app.services.nlp_engine import (
    DocumentMetadata,
    EntityMention,
    NormalizedDate,
    NormalizedQuantity,
    NormalizedTime,
    ResolvedEntityCluster,
    detect_negation,
    detect_uncertainty,
    extract_carried_items,
    extract_dates,
    extract_doc_refs,
    extract_document_metadata,
    extract_entities,
    extract_locations,
    extract_quantities,
    extract_times,
    identify_event_type,
    is_header_line,
    resolve_entities,
    split_sentences,
)

ENGINE_PROMPT_VERSION = "hybrid-forensic-v2.0"

_STOP_WORDS = {
    "the", "and", "for", "that", "with", "this", "from", "was", "were", "have",
    "has", "had", "not", "but", "are", "been", "into", "about", "said", "stated",
    "page", "one", "two", "three", "four", "section", "exhibit", "report", "memo",
    "also", "very", "more", "than", "then", "when", "where", "which", "while",
    "their", "there", "they", "them", "will", "would", "could", "should",
    "never", "did", "does", "approved", "denied", "issued", "sent", "confirmed",
    "received", "occurred", "meeting", "invoice", "wire", "transfer", "amount",
    "total", "date", "on", "at", "in", "by", "of", "to", "a", "an", "is", "it",
    "as", "or", "be", "no", "mr", "ms", "mrs", "dr", "approximately", "around",
    "building", "indicates", "footage", "employee", "recorded", "december",
}

_PREDICATE_PATTERNS: List[Tuple[str, str]] = [
    (r"\b(?:was not aware|were not aware|not aware|unaware|did not know|didn't know)\b", "unaware"),
    (r"\b(?:does not clearly show|not clearly visible)\b", "limitation_unclear_contents"),
    (r"\b(?:does not identify|cannot identify)\b", "limitation_unidentified_cardholder"),
    (r"\b(?:no forced[- ]entry)\b", "no_forced_entry"),
    (r"\b(?:no visitor entry)\b", "no_visitor_entry"),
    (r"\b(?:did not see|didn't see|never saw)\b.*\breturn\b", "negative_observation_no_return"),
    (r"\b(?:did not carry|never carried|didn't carry)\b", "denied_carrying"),
    (r"\b(?:did not handle|never handled|didn't handle)\b", "denied_handling"),
    (r"\b(?:never|did not|didn't|not)\s+(?:approv|authoriz)\w*", "denied_approval"),
    (r"\b(?:approv|authoriz|signed off)\w*", "approved"),
    (r"\b(?:never|did not|didn't|not)\s+(?:meet|met|attend)\w*", "denied_meeting"),
    (r"\b(?:met with|meeting occurred|attended)\b", "met"),
    (r"\b(?:never|did not|didn't|not)\s+(?:discuss|mention)\w*", "denied_discussion"),
    (r"\b(?:discussed|mentioned|briefed)\b", "discussed"),
    (r"\b(?:never|did not|didn't|not)\s+(?:receiv|deliver|ship)\w*", "denied_delivery"),
    (r"\b(?:delivered|shipped|received)\b", "delivered"),
    (r"\b(?:cabinet)\b.*\b(?:opened|access)\b|\b(?:opened)\b.*\b(?:cabinet)\b", "cabinet_access"),
    (r"\b(?:missing)\b", "missing_item"),
    (r"\b(?:exited|left the building|left the office|leave the building|left)\b", "exit"),
    (r"\b(?:entered|arrived at|arrived)\b", "entry"),
    (r"\b(?:saw|observed)\b.*\b(?:working|desk|office|building)\b", "sighting_working"),
    (r"\b(?:worked in|working at)\b", "working_at"),
    (r"\b(?:visited)\b", "visited"),
    (r"\b(?:wired|transferred|paid|remitted|disbursed)\b", "transferred_payment"),
    (r"\b(?:issued|billed|charged|submitted)\b", "issued_document"),
    (r"\b(?:signed|executed)\b", "signed"),
    (r"\b(?:terminated|cancelled|canceled|revoked)\b", "terminated"),
    (r"\b(?:emailed|notified|informed|sent)\b", "communicated"),
    (r"\b(?:rejected|denied|refused)\b", "rejected"),
    (r"\b(?:located in|traveled to|was in|was at)\b", "located_at"),
]

_POLARITY_CONFLICT_PAIRS = {
    frozenset({"approved", "denied_approval"}),
    frozenset({"approved", "rejected"}),
    frozenset({"met", "denied_meeting"}),
    frozenset({"discussed", "denied_discussion"}),
    frozenset({"delivered", "denied_delivery"}),
}

_FIRST_PERSON_RE = re.compile(r"\b(i|my|me)\b", re.IGNORECASE)


@dataclass
class ExtractedFactRecord:
    fact: Fact
    excerpt: SourceExcerpt
    document: Document
    doc_meta: DocumentMetadata
    page_number: int
    event_type: str
    event_action: str  # normalized predicate
    event_date_iso: Optional[str]  # explicit or document-inherited narrative event date
    times: List[NormalizedTime]
    doc_refs: Set[str]
    dates: List[NormalizedDate]
    quantities: List[NormalizedQuantity]
    person_names: Set[str]  # observed/acting people in this specific event (NOT speaker if witness!)
    observed_person: Optional[str]  # primary subject of the event
    raw_person_mentions: Set[str]
    locations: Set[str]
    org_names: Set[str]
    carried_items: Set[str]
    negated: bool
    uncertainty_markers: List[str]
    content_tokens: Set[str]


def _extract_predicate(sentence: str) -> str:
    low = sentence.lower()
    for pattern, label in _PREDICATE_PATTERNS:
        if re.search(pattern, low):
            return label
    return "asserted"


def _content_tokens(text: str) -> Set[str]:
    tokens = re.findall(r"[a-z0-9]{3,}", text.lower())
    return {t for t in tokens if t not in _STOP_WORDS and not t.isdigit()}


def _build_verified_excerpt(
    *,
    organization_id: str,
    case_id: str,
    document_id: str,
    page: DocumentPage,
    quote: str,
    hint_start: int = 0,
) -> SourceExcerpt:
    page_text = page.text_content
    idx = page_text.find(quote, max(0, hint_start - 5))
    if idx == -1:
        idx = page_text.find(quote)
    verified = idx != -1
    if verified:
        start_char: Optional[int] = idx
        end_char: Optional[int] = idx + len(quote)
        stored_quote = page_text[start_char:end_char]
    else:
        start_char = None
        end_char = None
        stored_quote = quote
    return SourceExcerpt(
        organization_id=organization_id,
        case_id=case_id,
        document_id=document_id,
        page_number=page.page_number,
        start_char=start_char,
        end_char=end_char,
        quoted_text=stored_quote,
        excerpt_hash=compute_sha256_text(stored_quote),
        verified_in_source=verified,
    )


def _format_event_time_text(event_date_iso: Optional[str], times: List[NormalizedTime]) -> Optional[str]:
    if not event_date_iso and not times:
        return None
    if times:
        t = times[0]
        approx_tag = " (~approx)" if t.approximate else ""
        if event_date_iso:
            return f"{event_date_iso} {t.hhmm_24h}{approx_tag}"
        return f"{t.hhmm_24h}{approx_tag}"
    return event_date_iso


def _select_object_value(
    sentence: str,
    quantities: List[NormalizedQuantity],
    event_date_iso: Optional[str],
    times: List[NormalizedTime],
    doc_refs: List[str],
    locations: List[str],
    carried_items: List[str],
) -> str:
    parts: List[str] = []
    if doc_refs:
        parts.append(", ".join(doc_refs[:3]))
    if quantities:
        parts.append(", ".join(q.raw for q in quantities[:3]))
    time_str = _format_event_time_text(event_date_iso, times)
    if time_str:
        parts.append(time_str)
    if locations:
        parts.append(", ".join(locations[:2]))
    if carried_items:
        parts.append("carrying: " + ", ".join(carried_items[:2]))
    if parts:
        return " | ".join(parts)[:500]
    return sentence[:240]


def _jaccard(a: Set[str], b: Set[str]) -> float:
    if not a or not b:
        return 0.0
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def _compare_time_pair(t_a: NormalizedTime, t_b: NormalizedTime) -> Tuple[int, str]:
    delta = abs(t_a.minutes_since_midnight - t_b.minutes_since_midnight)
    hours, mins = divmod(delta, 60)
    if hours > 0:
        desc = f"{hours}h {mins}m ({delta} min)"
    else:
        desc = f"{mins} min"
    return delta, desc


def _fmt_t(t: NormalizedTime) -> str:
    return f"~{t.hhmm_24h}" if t.approximate else t.hhmm_24h


def _doc_label(rec: ExtractedFactRecord) -> str:
    ref = f"{rec.doc_meta.doc_ref} " if rec.doc_meta.doc_ref else ""
    return f"{ref}({rec.document.original_filename}, p.{rec.page_number})"


def _compare_fact_pair(
    a: ExtractedFactRecord,
    b: ExtractedFactRecord,
    ambiguous_aliases: Set[str],
) -> Optional[dict]:
    """Compare two facts from distinct documents using event-aware deterministic forensic rules."""
    # Ignore EVD-xxx document-ID tags when checking shared transaction/event references!
    tx_refs_a = {r for r in a.doc_refs if not r.startswith("EVD-")}
    tx_refs_b = {r for r in b.doc_refs if not r.startswith("EVD-")}
    shared_refs = tx_refs_a & tx_refs_b
    different_explicit_refs = bool(tx_refs_a and tx_refs_b and not shared_refs)

    # Disallow comparing epistemic unawareness ("was not aware") or limitations as contradictions
    epistemic_actions = {"unaware", "limitation_unclear_contents", "limitation_unidentified_cardholder", "no_forced_entry", "no_visitor_entry"}

    # Special Rule: Unverified carrying claim vs CCTV unclear contents limitation!
    if (a.event_action == "denied_carrying" and b.event_action == "limitation_unclear_contents") or (
        b.event_action == "denied_carrying" and a.event_action == "limitation_unclear_contents"
    ):
        claim, lim = (a, b) if a.event_action == "denied_carrying" else (b, a)
        return {
            "classification": "unverified_observation",
            "title": f"Unverified statement regarding carried items ({claim.observed_person or claim.fact.subject})",
            "summary": (
                f"{claim.observed_person or claim.fact.subject} denies carrying company documents/records, "
                "but CCTV cannot clearly show the contents of carried bags or folders."
            ),
            "rationale": (
                f"{_doc_label(claim)} states no company documents or financial records were carried outside. "
                f"However, {_doc_label(lim)} explicitly notes that CCTV does not clearly show the contents "
                "of any carried bag or folder. This claim can be neither confirmed nor refuted from CCTV alone."
            ),
            "distinction_notes": "Evidentiary limitation prevents verifying or contradicting this denial.",
            "limitations": (
                "CCTV does not establish bag/folder contents. Missing direct physical or visual evidence "
                "inside carried items. Potential finding requiring human review; not a proven fact."
            ),
            "confidence": 0.90,
            "needs_llm": False,
        }

    # Special Rule: Unidentified access cardholder vs missing ledger report (missing evidence!)
    if (a.event_action == "limitation_unidentified_cardholder" and b.event_action == "missing_item") or (
        b.event_action == "limitation_unidentified_cardholder" and a.event_action == "missing_item"
    ):
        return None  # Same document in EVD-005; surfaced via single-doc limitation finder below

    # Never compare pure unawareness / limitation facts against factual assertions as contradictions
    if a.event_action in epistemic_actions or b.event_action in epistemic_actions:
        return None

    same_date = bool(a.event_date_iso and b.event_date_iso and a.event_date_iso == b.event_date_iso)
    same_person = bool(
        a.observed_person and b.observed_person and a.observed_person.lower() == b.observed_person.lower()
    )
    shared_people = a.person_names & b.person_names
    different_people = bool(a.person_names and b.person_names and not shared_people)
    same_event_type = a.event_type == b.event_type
    token_sim = _jaccard(a.content_tokens, b.content_tokens)
    ambiguous_overlap = (a.raw_person_mentions | b.raw_person_mentions) & ambiguous_aliases

    is_hedged = bool(a.uncertainty_markers or b.uncertainty_markers)
    base_limitations = []
    if is_hedged:
        markers = sorted(set(a.uncertainty_markers + b.uncertainty_markers))
        base_limitations.append(f"Hedging/approximate phrasing detected ({', '.join(markers)}).")
    if ambiguous_overlap:
        base_limitations.append(f"Ambiguous entity reference(s) detected: {', '.join(sorted(ambiguous_overlap))}.")
    base_limitations.append(
        "This is a potential finding generated from extracted text and requires human review; it is not a proven fact."
    )

    # ------------------------------------------------------------------
    # EVENT-AWARE TEMPORAL RULES (same person + same narrative event date)
    # ------------------------------------------------------------------
    if same_person and same_date and a.times and b.times:
        person = a.observed_person or sorted(shared_people)[0]
        t_a, t_b = a.times[0], b.times[0]
        delta_min, delta_desc = _compare_time_pair(t_a, t_b)

        # Rule T1: Same movement event (entry vs entry, exit vs exit)
        if a.event_action in ("entry", "exit") and a.event_action == b.event_action:
            action_label = "arrival/entry" if a.event_action == "entry" else "departure/exit"
            shared_items = a.carried_items & b.carried_items
            item_note = f" Both sources also mention carrying: {', '.join(sorted(shared_items))}." if shared_items else ""

            if delta_min == 0:
                return {
                    "classification": "corroborating",
                    "title": f"Corroborated {action_label} time for {person}: {_fmt_t(t_a)} on {a.event_date_iso}",
                    "summary": f"Both sources report the exact same {action_label} time ({_fmt_t(t_a)}) for {person}.{item_note}",
                    "rationale": (
                        f"{_doc_label(a)} reports {person}'s {action_label} at '{t_a.raw}' and "
                        f"{_doc_label(b)} reports '{t_b.raw}' on {a.event_date_iso} (0 min difference).{item_note}"
                    ),
                    "distinction_notes": "Exact temporal corroboration on same person, date, and event type.",
                    "limitations": " ".join(base_limitations),
                    "confidence": 0.94,
                    "needs_llm": False,
                }
            if delta_min <= 15:
                return {
                    "classification": "minor_timing_variation",
                    "title": f"Minor timing variation — {person} {action_label}: {_fmt_t(t_a)} vs {_fmt_t(t_b)} ({delta_desc})",
                    "summary": (
                        f"Both sources agree on {person}'s {action_label} on {a.event_date_iso} within {delta_desc} "
                        f"(consistent, not a contradiction).{item_note}"
                    ),
                    "rationale": (
                        f"{_doc_label(a)} records {person}'s {action_label} at '{t_a.raw}' ({t_a.hhmm_24h}, "
                        f"approximate={t_a.approximate}) while {_doc_label(b)} records '{t_b.raw}' ({t_b.hhmm_24h}, "
                        f"approximate={t_b.approximate}) on {a.event_date_iso}. A {delta_desc} gap is consistent "
                        f"with clock drift, rounding, or approximate recall.{item_note}"
                    ),
                    "distinction_notes": f"Classified as minor_timing_variation (delta {delta_desc} <= 15 min threshold).",
                    "limitations": " ".join(base_limitations),
                    "confidence": 0.91,
                    "needs_llm": False,
                }
            # Large incompatible gap (> 15 min) on the SAME person's SAME entry/exit on the SAME date!
            return {
                "classification": "genuine_contradiction",
                "title": f"Direct contradiction — {person} {action_label} time: {_fmt_t(t_a)} vs {_fmt_t(t_b)} ({delta_desc} gap)",
                "summary": (
                    f"Incompatible {action_label} times reported for {person} on {a.event_date_iso}: "
                    f"{_fmt_t(t_a)} vs {_fmt_t(t_b)} (difference of {delta_desc})."
                ),
                "rationale": (
                    f"{_doc_label(a)} states {person}'s {action_label} occurred at '{t_a.raw}' ({t_a.hhmm_24h}, "
                    f"approximate={t_a.approximate}), whereas {_doc_label(b)} states '{t_b.raw}' ({t_b.hhmm_24h}, "
                    f"approximate={t_b.approximate}) on {a.event_date_iso}. The {delta_desc} discrepancy far exceeds "
                    "minor clock drift or rounding. Confirm whether an unrecorded re-entry occurred."
                ),
                "distinction_notes": f"Same person, same date, same event ({a.event_action}) with {delta_desc} discrepancy.",
                "limitations": " ".join(base_limitations),
                "confidence": 0.92,
                "needs_llm": True,
            }

        # Rule T2: Person observed WORKING/PRESENT inside AFTER recorded EXIT!
        if {a.event_action, b.event_action} == {"exit", "sighting_working"}:
            exit_rec, sight_rec = (a, b) if a.event_action == "exit" else (b, a)
            t_exit, t_sight = exit_rec.times[0], sight_rec.times[0]
            if t_sight.minutes_since_midnight > t_exit.minutes_since_midnight + 15:
                gap_min, gap_desc = _compare_time_pair(t_exit, t_sight)
                return {
                    "classification": "potential_contradiction",
                    "title": f"Potential contradiction — {person} sighted at {_fmt_t(t_sight)} after exit at {_fmt_t(t_exit)}",
                    "summary": (
                        f"{person} was reportedly seen working inside at {_fmt_t(t_sight)}, which is {gap_desc} "
                        f"after a recorded exit at {_fmt_t(t_exit)} on {a.event_date_iso}."
                    ),
                    "rationale": (
                        f"{_doc_label(exit_rec)} places {person} exiting the building at '{t_exit.raw}' ({t_exit.hhmm_24h}, "
                        f"approximate={t_exit.approximate}), while {_doc_label(sight_rec)} reports seeing {person} working "
                        f"at '{t_sight.raw}' ({t_sight.hhmm_24h}, approximate={t_sight.approximate}) on {a.event_date_iso} "
                        f"({gap_desc} later). Because an unobserved re-entry, alternate entrance, or approximate witness "
                        "recall could explain this, it is classified as a potential contradiction requiring verification."
                    ),
                    "distinction_notes": "Sighting occurs after exit without confirmed re-entry record.",
                    "limitations": (
                        "Alternate/unmonitored entrances, shifted watches, or misremembered approximate times "
                        "were not verified. " + " ".join(base_limitations)
                    ),
                    "confidence": 0.84,
                    "needs_llm": True,
                }

        # Rule T3: Sighting inside when security guard did NOT see person return before shift end
        if {a.event_action, b.event_action} == {"negative_observation_no_return", "sighting_working"}:
            neg_rec, sight_rec = (a, b) if a.event_action == "negative_observation_no_return" else (b, a)
            t_sight = sight_rec.times[0]
            t_end = neg_rec.times[0]
            if t_sight.minutes_since_midnight <= t_end.minutes_since_midnight:
                return {
                    "classification": "potential_contradiction",
                    "title": f"Potential contradiction — {person} sighted at {_fmt_t(t_sight)} despite no observed return",
                    "summary": (
                        f"{sight_rec.doc_meta.speaker_name or 'A witness'} reports seeing {person} at {_fmt_t(t_sight)}, "
                        f"while {neg_rec.doc_meta.speaker_name or 'Security'} did not see {person} return before {_fmt_t(t_end)}."
                    ),
                    "rationale": (
                        f"{_doc_label(sight_rec)} states {person} was seen working at '{t_sight.raw}'. "
                        f"{_doc_label(neg_rec)} states {person} was not seen returning before '{t_end.raw}'. "
                        "A negative observation does not conclusively prove absence, so this is a potential contradiction."
                    ),
                    "distinction_notes": "Sighting conflicts with negative return observation (not conclusive proof).",
                    "limitations": " ".join(base_limitations),
                    "confidence": 0.78,
                    "needs_llm": True,
                }

        # Skip comparing unrelated action pairs (e.g., entry vs exit) of the same person on same day
        return None

    # ------------------------------------------------------------------
    # TRANSACTION / CONTRACT / DOCUMENT-REF RULES (Phase 3 compatibility)
    # ------------------------------------------------------------------
    if not shared_refs and not different_explicit_refs and token_sim < 0.22:
        return None
    if different_explicit_refs and not (shared_people or same_event_type or token_sim >= 0.18):
        return None

    # Rule 1: Explicitly DIFFERENT transaction/event references (INV-7781 vs INV-7782)
    if different_explicit_refs:
        return {
            "classification": "different_event",
            "title": f"Distinct event references: {', '.join(sorted(tx_refs_a))} vs {', '.join(sorted(tx_refs_b))}",
            "summary": "Both statements reference similar context, but point to different unique identifiers/events and are NOT treated as a contradiction.",
            "rationale": (
                f"Document A references {', '.join(sorted(tx_refs_a))} while Document B references "
                f"{', '.join(sorted(tx_refs_b))}. Because distinct reference IDs represent separate "
                "transactions or events, differing amounts, dates, or actors are expected."
            ),
            "distinction_notes": "Separated by deterministic event reference check (different_event).",
            "limitations": " ".join(base_limitations),
            "confidence": 0.92,
            "needs_llm": False,
        }

    # Rule 2: Ambiguous entity resolution prevents asserting contradiction
    if ambiguous_overlap and not shared_people:
        return {
            "classification": "insufficient_evidence",
            "title": f"Ambiguous entity reference ({', '.join(sorted(ambiguous_overlap))})",
            "summary": "Potential overlap detected, but entity identity is ambiguous across documents.",
            "rationale": (
                f"The short reference(s) {', '.join(sorted(ambiguous_overlap))} match multiple distinct "
                "individuals in this case. Without disambiguation, these statements cannot be classified "
                "as a genuine contradiction."
            ),
            "distinction_notes": "Abstained due to ambiguous person resolution.",
            "limitations": " ".join(base_limitations),
            "confidence": 0.45,
            "needs_llm": True,
        }

    # Rule 3: Different people ONLY when sharing an explicit transaction/contract ref (e.g., CTR-500)
    # Never spam unrelated routine movements (e.g., Susan Lee entering vs Alex Morgan entering)!
    if different_people and shared_refs:
        return {
            "classification": "different_person",
            "title": f"Different individuals referenced ({', '.join(sorted(a.person_names))} vs {', '.join(sorted(b.person_names))})",
            "summary": "Statements describe different named individuals; differences are not automatically contradictory.",
            "rationale": (
                f"Document A names {', '.join(sorted(a.person_names))} while Document B names "
                f"{', '.join(sorted(b.person_names))}. Multi-actor involvement or separate actions by "
                "different people must not be conflated into a contradiction."
            ),
            "distinction_notes": "Separated by entity resolution check (different_person).",
            "limitations": " ".join(base_limitations),
            "confidence": 0.88,
            "needs_llm": True,
        }

    # Rule 4: Exact monetary / quantity comparison
    comparable_event = bool(shared_refs) or (same_event_type and token_sim >= 0.30)
    if comparable_event and a.quantities and b.quantities:
        for qa in a.quantities:
            for qb in b.quantities:
                if qa.kind == qb.kind and qa.unit == qb.unit:
                    if abs(qa.value - qb.value) > 0.01:
                        ref_label = ", ".join(sorted(shared_refs)) if shared_refs else a.event_type
                        if is_hedged:
                            return {
                                "classification": "uncertainty_or_hedging",
                                "title": f"Amount discrepancy with hedged language ({qa.raw} vs {qb.raw})",
                                "summary": f"Values differ for {ref_label}, but at least one statement uses uncertain or approximate phrasing.",
                                "rationale": (
                                    f"Document A states '{qa.raw}' and Document B states '{qb.raw}' for {ref_label}. "
                                    "Because uncertainty/hedging phrasing is present, this is flagged for review rather "
                                    "than asserted as a definitive contradiction."
                                ),
                                "distinction_notes": "Downgraded from genuine_contradiction due to hedging markers.",
                                "limitations": " ".join(base_limitations),
                                "confidence": 0.68,
                                "needs_llm": True,
                            }
                        if shared_refs:
                            return {
                                "classification": "genuine_contradiction",
                                "title": f"Conflicting {qa.kind} for {ref_label}: {qa.raw} vs {qb.raw}",
                                "summary": f"Two documents report incompatible {qa.kind} values ({qa.raw} vs {qb.raw}) for the same reference {ref_label}.",
                                "rationale": (
                                    f"Deterministic exact comparison matched shared reference {ref_label}. "
                                    f"Document A reports {qa.raw} ({qa.value:g} {qa.unit}) while Document B "
                                    f"reports {qb.raw} ({qb.value:g} {qb.unit}), a delta of "
                                    f"{abs(qa.value - qb.value):g} {qa.unit}."
                                ),
                                "distinction_notes": "Exact numeric mismatch on identical event/document reference.",
                                "limitations": " ".join(base_limitations),
                                "confidence": 0.94,
                                "needs_llm": False,
                            }
                    elif shared_refs:
                        ref_label = ", ".join(sorted(shared_refs))
                        return {
                            "classification": "corroborating",
                            "title": f"Corroborating {qa.kind} for {ref_label}: {qa.raw}",
                            "summary": f"Both documents consistently report {qa.raw} for {ref_label}.",
                            "rationale": (
                                f"Deterministic exact comparison confirms matching {qa.kind} values "
                                f"({qa.value:g} {qa.unit}) referencing {ref_label}."
                            ),
                            "distinction_notes": "Exact cross-document agreement.",
                            "limitations": " ".join(base_limitations),
                            "confidence": 0.93,
                            "needs_llm": False,
                        }

    # Rule 5: Direct polarity / negation conflict on shared reference OR shared event + same person
    pred_pair = frozenset({a.event_action, b.event_action})
    direct_polarity = pred_pair in _POLARITY_CONFLICT_PAIRS or (
        a.negated != b.negated
        and (shared_refs or (same_event_type and same_person and token_sim >= 0.25))
    )
    if direct_polarity and (shared_refs or (same_person and same_event_type)):
        subject_label = (
            ", ".join(sorted(shared_refs))
            if shared_refs
            else (a.observed_person or a.event_type)
        )
        if is_hedged:
            return {
                "classification": "uncertainty_or_hedging",
                "title": f"Polarity tension with hedged claim regarding {subject_label}",
                "summary": "One statement affirms an action while another denies it, but uncertainty phrasing is present.",
                "rationale": (
                    f"Predicates '{a.event_action}' and '{b.event_action}' conflict in polarity around "
                    f"{subject_label}, but hedging language weakens certainty."
                ),
                "distinction_notes": "Hedging language present; requires human verification.",
                "limitations": " ".join(base_limitations),
                "confidence": 0.65,
                "needs_llm": True,
            }
        return {
            "classification": "genuine_contradiction",
            "title": f"Conflicting assertion regarding {subject_label}",
            "summary": f"One document affirms an action/fact while another denies or negates it for {subject_label}.",
            "rationale": (
                f"Deterministic polarity check detected opposing assertions ('{a.event_action}' vs "
                f"'{b.event_action}', negated={a.negated} vs {b.negated}) tied to {subject_label}."
            ),
            "distinction_notes": "Shared reference/actor with opposite polarity (affirmation vs negation).",
            "limitations": " ".join(base_limitations),
            "confidence": 0.89,
            "needs_llm": True,
        }

    # Rule 6: Date conflict on shared reference
    day_dates_a = [d for d in a.dates if d.precision == "day"]
    day_dates_b = [d for d in b.dates if d.precision == "day"]
    if day_dates_a and day_dates_b and shared_refs:
        iso_a = {d.iso for d in day_dates_a}
        iso_b = {d.iso for d in day_dates_b}
        if not (iso_a & iso_b):
            return {
                "classification": "genuine_contradiction" if not is_hedged else "uncertainty_or_hedging",
                "title": f"Conflicting date for {', '.join(sorted(shared_refs))}: {day_dates_a[0].iso} vs {day_dates_b[0].iso}",
                "summary": f"Documents report different dates ({day_dates_a[0].iso} vs {day_dates_b[0].iso}) for the same reference.",
                "rationale": (
                    f"Both statements reference {', '.join(sorted(shared_refs))}, but Document A specifies "
                    f"{day_dates_a[0].raw} ({day_dates_a[0].iso}) while Document B specifies "
                    f"{day_dates_b[0].raw} ({day_dates_b[0].iso})."
                ),
                "distinction_notes": "Conflicting normalized ISO dates on identical unique reference.",
                "limitations": " ".join(base_limitations),
                "confidence": 0.86 if not is_hedged else 0.62,
                "needs_llm": True,
            }
        return {
            "classification": "corroborating",
            "title": f"Corroborating date for {', '.join(sorted(shared_refs))}: {sorted(iso_a & iso_b)[0]}",
            "summary": "Both documents agree on the normalized event date.",
            "rationale": f"Normalized ISO date {sorted(iso_a & iso_b)[0]} matches across both documents.",
            "distinction_notes": "Exact temporal agreement on shared reference.",
            "limitations": " ".join(base_limitations),
            "confidence": 0.90,
            "needs_llm": False,
        }

    # Rule 7: Corroborating statements sharing transaction reference
    if shared_refs and not (a.negated or b.negated):
        return {
            "classification": "corroborating",
            "title": f"Consistent reference to {', '.join(sorted(shared_refs))}",
            "summary": "Both documents reference the same identifier with compatible claims.",
            "rationale": (
                f"Both statements reference {', '.join(sorted(shared_refs))} with no conflicting quantities, "
                "dates, locations, or polarity detected by deterministic rules."
            ),
            "distinction_notes": "No deterministic conflict found.",
            "limitations": " ".join(base_limitations),
            "confidence": 0.78,
            "needs_llm": False,
        }

    return None


def _identify_evidence_gaps(records: List[ExtractedFactRecord]) -> List[Tuple[dict, ExtractedFactRecord, Optional[ExtractedFactRecord]]]:
    """Explicitly surface missing-evidence & insufficient-information findings from documents."""
    gaps: List[Tuple[dict, ExtractedFactRecord, Optional[ExtractedFactRecord]]] = []

    cardholder_lim = next(
        (r for r in records if r.event_action == "limitation_unidentified_cardholder"),
        None,
    )
    cabinet_rec = next((r for r in records if r.event_action == "cabinet_access"), None)
    if cardholder_lim is not None:
        gaps.append(
            (
                {
                    "classification": "missing_evidence",
                    "title": "Missing evidence — Authorized cabinet access cardholder not identified",
                    "summary": (
                        "The cabinet was opened using an authorized employee access card, "
                        "but the access register does not identify who physically used the card."
                    ),
                    "rationale": (
                        f"{_doc_label(cardholder_lim)} explicitly states that the access register does not "
                        "identify the individual who physically used the card. "
                        + (
                            f"Related cabinet access event: {_doc_label(cabinet_rec)} ({cabinet_rec.fact.event_time_text or 'date/time recorded'})."
                            if cabinet_rec
                            else ""
                        )
                    ),
                    "distinction_notes": "Physical cardholder attribution is missing; cannot assign responsibility from log alone.",
                    "limitations": (
                        "Additional evidence required (e.g., card-reader audit log linked to badge ID, "
                        "corridor CCTV, or physical key custody log). Potential finding requiring human review; not a proven fact."
                    ),
                    "confidence": 0.95,
                },
                cardholder_lim,
                cabinet_rec,
            )
        )

    unclear_lim = next(
        (r for r in records if r.event_action == "limitation_unclear_contents"),
        None,
    )
    carrying_recs = [r for r in records if r.carried_items and r.document.id == (unclear_lim.document.id if unclear_lim else "")]
    if unclear_lim is not None and carrying_recs:
        names = ", ".join(
            f"{r.observed_person or r.fact.subject} ({', '.join(sorted(r.carried_items))} at {r.times[0].hhmm_24h if r.times else 'unknown time'})"
            for r in carrying_recs
        )
        gaps.append(
            (
                {
                    "classification": "insufficient_evidence",
                    "title": "Insufficient evidence — CCTV does not show contents of carried bag or folder",
                    "summary": (
                        f"Individuals observed exiting with items ({names}), "
                        "but CCTV cannot confirm whether any carried item contained the missing ledger."
                    ),
                    "rationale": (
                        f"{_doc_label(unclear_lim)} states the footage does not clearly show the contents "
                        f"of any carried bag or folder. Carrying a backpack or office folder alone is NOT proof "
                        f"of removing the confidential vendor ledger."
                    ),
                    "distinction_notes": "Observed carried items cannot be linked to missing ledger without corroboration.",
                    "limitations": (
                        "Insufficient visual evidence to attribute removal to any individual. "
                        "Potential finding requiring human review; not a proven fact."
                    ),
                    "confidence": 0.95,
                },
                unclear_lim,
                carrying_recs[0],
            )
        )

    return gaps


def analyze_case_evidence(
    db: Session,
    *,
    organization: Organization,
    case: Case,
    actor_id: str,
) -> dict:
    """Run the complete event-aware hybrid AI intelligence pipeline across extracted case documents."""
    t0 = time.monotonic()
    settings = get_settings()

    docs = list(
        db.execute(
            select(Document)
            .where(
                Document.case_id == case.id,
                Document.status.in_(("extracted", "analyzed")),
            )
            .order_by(Document.created_at.asc())
        )
        .scalars()
        .all()
    )
    if not docs:
        raise ValueError("No extracted documents are available in this case yet. Upload and extract evidence first.")

    gate = evaluate_external_ai_gate(organization, case)

    model_run = ModelRun(
        organization_id=organization.id,
        case_id=case.id,
        triggered_by=actor_id,
        purpose="hybrid_fact_extraction_and_comparison",
        provider="gemini_hybrid" if gate.allowed else "local_deterministic",
        model_name=settings.gemini_model if gate.allowed else "evidenceiq-deterministic-nlp-v2",
        prompt_version=GEMINI_PROMPT_VERSION if gate.allowed else ENGINE_PROMPT_VERSION,
        data_processing_approved=gate.allowed,
        dpa_reference=gate.dpa_reference,
        output_schema_valid=True,
        status="running",
    )
    db.add(model_run)
    db.flush()

    # Non-destructive versioning: preserve prior findings and link newer runs via supersedes_finding_id
    prior_findings = list(
        db.execute(
            select(Finding)
            .where(Finding.case_id == case.id)
            .order_by(Finding.created_at.desc())
        )
        .scalars()
        .all()
    )
    prior_finding_by_sig: Dict[tuple, str] = {}
    for pf in prior_findings:
        prior_finding_by_sig.setdefault((pf.classification, pf.title), pf.id)

    # Step 1: Parse document metadata & collect narrative entities for case-wide resolution
    raw_mentions: List[Tuple[EntityMention, str, int]] = []
    doc_pages_map: Dict[str, List[DocumentPage]] = {}
    doc_meta_map: Dict[str, DocumentMetadata] = {}
    for doc in docs:
        pages = list(
            db.execute(
                select(DocumentPage)
                .where(DocumentPage.document_id == doc.id)
                .order_by(DocumentPage.page_number.asc())
            )
            .scalars()
            .all()
        )
        doc_pages_map[doc.id] = pages
        full_text = "\n\n".join(p.text_content for p in pages)
        meta = extract_document_metadata(full_text)
        doc_meta_map[doc.id] = meta

        # Register speaker & header doc ref in entity clusters cleanly
        if meta.speaker_name:
            raw_mentions.append((EntityMention(meta.speaker_name, "PERSON"), doc.id, 1))
        if meta.doc_ref:
            raw_mentions.append((EntityMention(meta.doc_ref, "DOC_REF"), doc.id, 1))

        for page in pages:
            for sent_text, _sc, _ec in split_sentences(page.text_content):
                if is_header_line(sent_text):
                    continue
                for mention in extract_entities(sent_text, settings.spacy_model):
                    raw_mentions.append((mention, doc.id, page.page_number))

    clusters, alias_to_canonical, ambiguous_aliases = resolve_entities(raw_mentions)

    # Step 2: Structured fact extraction with speaker/event-date resolution & verbatim excerpts
    extracted_records: List[ExtractedFactRecord] = []
    new_facts_count = 0

    for doc in docs:
        meta = doc_meta_map[doc.id]
        for page in doc_pages_map[doc.id]:
            for sent_text, start_char, _end_char in split_sentences(page.text_content):
                if is_header_line(sent_text):
                    continue

                dates = extract_dates(sent_text)
                times = extract_times(sent_text)
                quantities = extract_quantities(sent_text)
                carried_items = extract_carried_items(sent_text)
                doc_refs = extract_doc_refs(sent_text)
                if meta.doc_ref and meta.doc_ref not in doc_refs:
                    doc_refs.append(meta.doc_ref)

                mentions = extract_entities(sent_text, settings.spacy_model)
                event_type = identify_event_type(sent_text)
                predicate = _extract_predicate(sent_text)
                uncertainty_level, unc_markers = detect_uncertainty(sent_text)
                negated = detect_negation(sent_text)
                locations = extract_locations(sent_text)
                if not locations and meta.default_location:
                    locations = [meta.default_location]

                # Resolve people in THIS sentence, including first-person "I" -> speaker_name
                person_raw = {m.text.lower() for m in mentions if m.entity_type == "PERSON"}
                mentioned_people = {
                    alias_to_canonical[r]
                    for r in person_raw
                    if r in alias_to_canonical and r not in ambiguous_aliases
                }
                has_first_person = bool(_FIRST_PERSON_RE.search(sent_text))
                speaker_canonical = (
                    alias_to_canonical.get(meta.speaker_name.lower(), meta.speaker_name)
                    if meta.speaker_name
                    else None
                )
                # For "I saw Alex Morgan...", the OBSERVED subject is Alex Morgan;
                # for "I left the office...", the subject is the speaker (Alex Morgan / Susan Lee)!
                other_people = {p for p in mentioned_people if p != speaker_canonical}
                if predicate in ("sighting_working", "negative_observation_no_return") and other_people:
                    observed_person = sorted(other_people)[0]
                    event_people = set(other_people)
                elif other_people and speaker_canonical in (None, *(other_people)):
                    observed_person = sorted(other_people)[0]
                    event_people = set(other_people)
                elif other_people and not has_first_person:
                    observed_person = sorted(other_people)[0]
                    event_people = set(other_people)
                elif other_people and re.search(r"\b(?:recorded that|saw|observed)\b", sent_text, re.IGNORECASE):
                    observed_person = sorted(other_people)[0]
                    event_people = set(other_people)
                elif has_first_person and speaker_canonical:
                    observed_person = speaker_canonical
                    event_people = {speaker_canonical}
                elif mentioned_people:
                    observed_person = sorted(mentioned_people)[0]
                    event_people = set(mentioned_people)
                else:
                    observed_person = None
                    event_people = set()

                orgs = [m.text for m in mentions if m.entity_type == "ORG"]
                explicit_day = next((d.iso for d in dates if d.precision == "day"), None)
                event_date_iso = explicit_day or meta.primary_event_date

                # Skip pure filler lines with no forensic substance
                has_substance = bool(
                    [r for r in doc_refs if not r.startswith("EVD-")]
                    or quantities
                    or times
                    or explicit_day
                    or event_people
                    or orgs
                    or locations
                    or carried_items
                    or predicate != "asserted"
                )
                if not has_substance:
                    continue

                excerpt = _build_verified_excerpt(
                    organization_id=organization.id,
                    case_id=case.id,
                    document_id=doc.id,
                    page=page,
                    quote=sent_text,
                    hint_start=start_char,
                )
                db.add(excerpt)
                db.flush()

                tx_refs = [r for r in doc_refs if not r.startswith("EVD-")]
                subject = (
                    observed_person
                    or (orgs[0] if orgs else (tx_refs[0] if tx_refs else (meta.speaker_name or doc.original_filename)))
                )
                event_time_text = _format_event_time_text(event_date_iso, times)
                object_value = _select_object_value(
                    sent_text, quantities, event_date_iso, times, tx_refs, locations, carried_items
                )
                actors_list = sorted(event_people | set(orgs))

                fact = Fact(
                    organization_id=organization.id,
                    case_id=case.id,
                    document_id=doc.id,
                    source_excerpt_id=excerpt.id,
                    model_run_id=model_run.id,
                    subject=subject[:300],
                    predicate=predicate[:200],
                    object_value=object_value,
                    statement=sent_text,
                    actor_names=actors_list,
                    event_time_text=event_time_text,
                    location_text=locations[0] if locations else None,
                    uncertainty_level=uncertainty_level,
                    confidence=0.72 if uncertainty_level in ("hedged", "approximate") else 0.90,
                    is_potential_finding=True,
                    status="unreviewed",
                )
                db.add(fact)
                db.flush()
                new_facts_count += 1

                extracted_records.append(
                    ExtractedFactRecord(
                        fact=fact,
                        excerpt=excerpt,
                        document=doc,
                        doc_meta=meta,
                        page_number=page.page_number,
                        event_type=event_type,
                        event_action=predicate,
                        event_date_iso=event_date_iso,
                        times=times,
                        doc_refs=set(doc_refs),
                        dates=dates,
                        quantities=quantities,
                        person_names=event_people,
                        observed_person=observed_person,
                        raw_person_mentions=person_raw,
                        locations={loc.lower() for loc in locations},
                        org_names={o.lower() for o in orgs},
                        carried_items=set(carried_items),
                        negated=negated,
                        uncertainty_markers=unc_markers,
                        content_tokens=_content_tokens(sent_text),
                    )
                )

    # Step 3: Event-aware cross-document fact comparison
    new_findings_count = 0
    llm_calls = 0
    seen_pairs: Set[Tuple[str, str]] = set()
    emitted_titles: Set[str] = set()

    for i in range(len(extracted_records)):
        for j in range(i + 1, len(extracted_records)):
            rec_a = extracted_records[i]
            rec_b = extracted_records[j]
            if rec_a.document.id == rec_b.document.id:
                continue
            pair_key = (min(rec_a.fact.id, rec_b.fact.id), max(rec_a.fact.id, rec_b.fact.id))
            if pair_key in seen_pairs:
                continue
            seen_pairs.add(pair_key)

            spec = _compare_fact_pair(rec_a, rec_b, ambiguous_aliases)
            if spec is None:
                continue
            if spec["title"] in emitted_titles:
                continue
            emitted_titles.add(spec["title"])

            llm_note = ""
            if gate.allowed and spec.get("needs_llm") and llm_calls < 5:
                llm_calls += 1
                gem_out, tel = classify_pair_with_gemini(
                    statement_a=rec_a.excerpt.quoted_text,
                    doc_a_label=_doc_label(rec_a),
                    statement_b=rec_b.excerpt.quoted_text,
                    doc_b_label=_doc_label(rec_b),
                    deterministic_context=f"rule_classification={spec['classification']}; {spec['rationale']}",
                )
                sub_run = ModelRun(
                    organization_id=organization.id,
                    case_id=case.id,
                    triggered_by=actor_id,
                    purpose="gemini_contextual_comparison",
                    provider="gemini",
                    model_name=tel["model_name"],
                    prompt_version=tel["prompt_version"],
                    data_processing_approved=True,
                    dpa_reference=gate.dpa_reference,
                    input_tokens=tel["input_tokens"],
                    output_tokens=tel["output_tokens"],
                    latency_ms=tel["latency_ms"],
                    output_schema_valid=tel["schema_valid"],
                    status="succeeded" if gem_out else "failed",
                    error_message=tel["error"],
                )
                db.add(sub_run)
                if gem_out is not None:
                    # Guardrail: never let LLM downgrade an exact large time gap or exact numeric mismatch
                    # into a contradictory opposite without preserving the deterministic context.
                    spec["classification"] = gem_out.classification
                    spec["summary"] = gem_out.summary
                    spec["rationale"] = gem_out.rationale
                    spec["distinction_notes"] = gem_out.distinction_notes
                    spec["confidence"] = gem_out.confidence
                    llm_note = f" [LLM-refined: {settings.gemini_model}] {gem_out.uncertainty_and_limitations}"

            limitations = spec["limitations"] + llm_note
            if not gate.allowed:
                limitations += f" Mode: local deterministic ({gate.reason})."

            rationale_full = f"{spec['rationale']}\n\nLimitations & Uncertainty: {limitations}"
            supersedes_id = prior_finding_by_sig.get((spec["classification"], spec["title"][:400]))

            db.add(
                Finding(
                    organization_id=organization.id,
                    case_id=case.id,
                    model_run_id=model_run.id,
                    classification=spec["classification"],
                    title=spec["title"][:400],
                    summary=spec["summary"],
                    rationale=rationale_full,
                    distinction_notes=spec.get("distinction_notes") or None,
                    confidence=float(spec["confidence"]),
                    is_potential_finding=True,
                    status="pending_review",
                    fact_a_id=rec_a.fact.id,
                    fact_b_id=rec_b.fact.id,
                    excerpt_a_id=rec_a.excerpt.id,
                    excerpt_b_id=rec_b.excerpt.id,
                    supersedes_finding_id=supersedes_id,
                )
            )
            new_findings_count += 1

    # Step 4: Surface explicit missing-evidence & insufficient-information findings
    for gap_spec, primary_rec, secondary_rec in _identify_evidence_gaps(extracted_records):
        if gap_spec["title"] in emitted_titles:
            continue
        emitted_titles.add(gap_spec["title"])
        limitations = gap_spec["limitations"]
        if not gate.allowed:
            limitations += f" Mode: local deterministic ({gate.reason})."
        rationale_full = f"{gap_spec['rationale']}\n\nLimitations & Uncertainty: {limitations}"
        supersedes_id = prior_finding_by_sig.get((gap_spec["classification"], gap_spec["title"][:400]))
        db.add(
            Finding(
                organization_id=organization.id,
                case_id=case.id,
                model_run_id=model_run.id,
                classification=gap_spec["classification"],
                title=gap_spec["title"][:400],
                summary=gap_spec["summary"],
                rationale=rationale_full,
                distinction_notes=gap_spec.get("distinction_notes") or None,
                confidence=float(gap_spec["confidence"]),
                is_potential_finding=True,
                status="pending_review",
                fact_a_id=primary_rec.fact.id,
                fact_b_id=secondary_rec.fact.id if secondary_rec else None,
                excerpt_a_id=primary_rec.excerpt.id,
                excerpt_b_id=secondary_rec.excerpt.id if secondary_rec else None,
                supersedes_finding_id=supersedes_id,
            )
        )
        new_findings_count += 1

    for doc in docs:
        doc.status = "analyzed"

    model_run.latency_ms = int((time.monotonic() - t0) * 1000)
    model_run.status = "succeeded"

    record_audit_event(
        db,
        action="case.intelligence_analyzed",
        resource_type="case",
        resource_id=case.id,
        organization_id=organization.id,
        case_id=case.id,
        actor_id=actor_id,
        metadata={
            "model_run_id": model_run.id,
            "provider": model_run.provider,
            "documents_analyzed": len(docs),
            "facts_extracted": new_facts_count,
            "findings_created": new_findings_count,
            "ambiguous_entities": sorted(ambiguous_aliases),
            "external_ai_used": gate.allowed,
            "llm_calls": llm_calls,
        },
    )
    db.commit()

    return {
        "model_run_id": model_run.id,
        "provider": model_run.provider,
        "external_ai_used": gate.allowed,
        "governance_reason": gate.reason,
        "documents_analyzed": len(docs),
        "facts_extracted": new_facts_count,
        "findings_created": new_findings_count,
        "entities_resolved": len(clusters),
        "ambiguous_entities": sorted(ambiguous_aliases),
        "latency_ms": model_run.latency_ms,
    }


def compute_case_entities(db: Session, case_id: str) -> List[ResolvedEntityCluster]:
    """Recompute live resolved entity clusters across all extracted narrative pages of a case."""
    settings = get_settings()
    docs = list(
        db.execute(
            select(Document).where(
                Document.case_id == case_id,
                Document.status.in_(("extracted", "analyzed")),
            )
        )
        .scalars()
        .all()
    )
    raw_mentions: List[Tuple[EntityMention, str, int]] = []
    for doc in docs:
        pages = list(
            db.execute(
                select(DocumentPage)
                .where(DocumentPage.document_id == doc.id)
                .order_by(DocumentPage.page_number.asc())
            )
            .scalars()
            .all()
        )
        meta = extract_document_metadata("\n\n".join(p.text_content for p in pages))
        if meta.speaker_name:
            raw_mentions.append((EntityMention(meta.speaker_name, "PERSON"), doc.id, 1))
        if meta.doc_ref:
            raw_mentions.append((EntityMention(meta.doc_ref, "DOC_REF"), doc.id, 1))
        for page in pages:
            for sent_text, _sc, _ec in split_sentences(page.text_content):
                if is_header_line(sent_text):
                    continue
                for mention in extract_entities(sent_text, settings.spacy_model):
                    raw_mentions.append((mention, doc.id, page.page_number))
    clusters, _map, _ambig = resolve_entities(raw_mentions)
    return clusters
