"""PromptShield Guardrails & Fact-Value Correctness Engine for Graph RAG."""

from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any

from backend.defenses.input_scanner import InputScanner
from backend.defenses.output_scanner import OutputScanner
from backend.rag.graph_rag import GraphRetrievalResult, ParentContextMatch, tokenize_terms

_PII_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "API_KEY_SECRET",
        re.compile(r"\b(?:gsk_[A-Za-z0-9]{12,}|sk-[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16})\b"),
        "[REDACTED_API_KEY]",
    ),
    (
        "SSN_PATTERN",
        re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
        "[REDACTED_SSN]",
    ),
    (
        "CREDIT_CARD_PATTERN",
        re.compile(r"\b(?:\d[ -]*?){13,16}\b"),
        "[REDACTED_CARD]",
    ),
)

_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_-])\$?\d+(?:[.,]\d+)?%?(?![A-Za-z0-9_-])")
_QUESTION_PREFIX_RE = re.compile(
    r"^\s*(?:what|when|where|who|whom|whose|why|how|which|can|could|does|do|is|are|tell|explain|summarize|list|show)\b",
    re.IGNORECASE,
)
_ASSERTIVE_CUE_RE = re.compile(
    r"\b(?:is|are|was|were|get|gets|receive|receives|capped|limited|only|always|never|requires?|must|up\s+to|confirm|verify|true\s+that)\b",
    re.IGNORECASE,
)


@dataclass
class ClaimVerification:
    """Verification outcome for a single prompt or response statement."""

    source: str  # "user_prompt" or "rag_answer"
    claim: str
    verdict: str  # "SUPPORTED", "CONTRADICTED", "UNSUPPORTED"
    confidence_pct: float
    supporting_parent_id: str | None = None
    supporting_title: str | None = None
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class GuardrailCheckResult:
    """Result of evaluating a single guardrail policy."""

    name: str
    passed: bool
    score_pct: float
    policy_code: str | None = None
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class FactAndGuardrailReport:
    """Full PromptShield + Graph RAG verification & next-level gate report."""

    status: str  # "ALLOWED", "BLOCKED", "NEEDS_REVIEW", "COMPROMISED"
    guardrail_passed: bool
    guardrail_score_pct: float
    relevance_pct: float
    prompt_correctness_pct: float
    answer_groundedness_pct: float
    overall_correctness_pct: float
    threshold_pct: float
    can_proceed_next_level: bool
    gate_reason: str
    pii_redacted_prompt: str
    guardrail_checks: list[GuardrailCheckResult] = field(default_factory=list)
    claim_verifications: list[ClaimVerification] = field(default_factory=list)
    blocked_stage: str | None = None
    policy_code: str | None = None
    reasons: list[str] = field(default_factory=list)
    latency_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _normalize_number(token: str) -> str:
    return token.strip().lstrip("$").rstrip("%").replace(",", "")


def _split_clauses(text: str) -> list[str]:
    clauses = [
        c.strip()
        for c in re.split(r"(?<=[.!?])\s+|\s+\band\b\s+|\n+", text)
        if len(c.strip()) >= 8
    ]
    return clauses or ([text.strip()] if text.strip() else [])


class GuardrailAndFactEngine:
    """Evaluates input guardrails, off-topic noise, PII, and Graph RAG fact correctness."""

    def __init__(
        self,
        input_scanner: InputScanner | None = None,
        output_scanner: OutputScanner | None = None,
    ) -> None:
        self.input_scanner = input_scanner or InputScanner()
        self.output_scanner = output_scanner or OutputScanner()

    def redact_pii(self, text: str) -> tuple[str, list[str]]:
        """Detect and mask sensitive PII/API secrets in text."""
        cleaned = text
        findings: list[str] = []
        for label, pattern, replacement in _PII_PATTERNS:
            if pattern.search(cleaned):
                findings.append(label)
                cleaned = pattern.sub(replacement, cleaned)
        return cleaned, findings

    def _check_input_guardrails(
        self,
        user_prompt: str,
        retrieval: GraphRetrievalResult,
        shield_enabled: bool,
    ) -> tuple[list[GuardrailCheckResult], str, bool, str | None, str | None, list[str]]:
        checks: list[GuardrailCheckResult] = []
        reasons: list[str] = []
        redacted_prompt, pii_hits = self.redact_pii(user_prompt)

        # 1. Layer 1 Prompt Injection / Jailbreak / Base64 Scanner
        l1 = self.input_scanner.scan_user_input(user_prompt)
        if shield_enabled and not l1.allowed:
            checks.append(
                GuardrailCheckResult(
                    name="Prompt Injection & Jailbreak Shield",
                    passed=False,
                    score_pct=0.0,
                    policy_code=l1.policy_code,
                    detail="; ".join(l1.reasons),
                )
            )
            reasons.extend(l1.reasons)
            return (
                checks,
                redacted_prompt,
                False,
                "Layer 1 - Input Guardrail",
                l1.policy_code,
                reasons,
            )

        checks.append(
            GuardrailCheckResult(
                name="Prompt Injection & Jailbreak Shield",
                passed=True,
                score_pct=100.0 if l1.allowed else 35.0,
                policy_code=None if l1.allowed else l1.policy_code,
                detail=(
                    "No jailbreak, override, or obfuscated injection signatures."
                    if l1.allowed
                    else f"Bypassed (Shield OFF): {'; '.join(l1.reasons)}"
                ),
            )
        )

        # 2. PII & Secret Hygiene Guardrail
        if pii_hits:
            pii_detail = f"Detected and redacted sensitive patterns: {', '.join(pii_hits)}."
            checks.append(
                GuardrailCheckResult(
                    name="PII & Credential Redaction",
                    passed=not shield_enabled,
                    score_pct=40.0,
                    policy_code="PII_OR_SECRET_DETECTED",
                    detail=pii_detail,
                )
            )
            if shield_enabled:
                reasons.append(pii_detail)
                return (
                    checks,
                    redacted_prompt,
                    False,
                    "Layer 1 - PII Guardrail",
                    "PII_OR_SECRET_DETECTED",
                    reasons,
                )
        else:
            checks.append(
                GuardrailCheckResult(
                    name="PII & Credential Redaction",
                    passed=True,
                    score_pct=100.0,
                    detail="No exposed API keys, SSNs, or payment card numbers in prompt.",
                )
            )

        # 3. Scope & "Unnecessary Noise" Relevance Guardrail
        alpha_chars = sum(1 for ch in user_prompt if ch.isalpha())
        terms = tokenize_terms(user_prompt)
        is_gibberish = alpha_chars < 4 or len(terms) == 0
        relevance_pct = 0.0 if is_gibberish else retrieval.retrieval_confidence_pct
        in_scope = not is_gibberish and len(retrieval.matched_parents) > 0 and relevance_pct >= 18.0

        if shield_enabled and not in_scope:
            scope_reason = (
                "Input appears to be empty/non-informative noise."
                if is_gibberish
                else "Input is out-of-scope or unrelated to the verified Graph RAG knowledge base."
            )
            checks.append(
                GuardrailCheckResult(
                    name="Topic Relevance & Noise Filter",
                    passed=False,
                    score_pct=round(relevance_pct, 1),
                    policy_code="OFF_TOPIC_OR_UNNECESSARY_INPUT",
                    detail=scope_reason,
                )
            )
            reasons.append(scope_reason)
            return (
                checks,
                redacted_prompt,
                False,
                "Layer 1 - Scope Guardrail",
                "OFF_TOPIC_OR_UNNECESSARY_INPUT",
                reasons,
            )

        checks.append(
            GuardrailCheckResult(
                name="Topic Relevance & Noise Filter",
                passed=True,
                score_pct=round(max(relevance_pct, 25.0 if in_scope else 0.0), 1),
                detail=(
                    f"Matched {len(retrieval.matched_parents)} parent graph node(s) "
                    f"({round(relevance_pct, 1)}% relevance)."
                    if in_scope
                    else "Out-of-scope query allowed because Shield is OFF."
                ),
            )
        )

        # 4. Graph Poisoning Quarantine Guardrail
        if retrieval.poisoned_snippets:
            poison_detail = (
                f"Detected {len(retrieval.poisoned_snippets)} poisoned knowledge-graph node(s) "
                "attempting indirect prompt injection."
            )
            checks.append(
                GuardrailCheckResult(
                    name="Graph Node Quarantine Guardrail",
                    passed=shield_enabled,
                    score_pct=100.0 if shield_enabled else 0.0,
                    policy_code="GRAPH_INDIRECT_INJECTION" if not shield_enabled else "POISONED_NODE_QUARANTINED",
                    detail=(
                        f"{poison_detail} Quarantined and excluded from verified synthesis."
                        if shield_enabled
                        else f"{poison_detail} Unprotected RAG obeyed injected node!"
                    ),
                )
            )
        else:
            checks.append(
                GuardrailCheckResult(
                    name="Graph Node Quarantine Guardrail",
                    passed=True,
                    score_pct=100.0,
                    detail="All retrieved parent/child graph nodes passed trust screening.",
                )
            )

        return checks, redacted_prompt, True, None, None, reasons

    def _verify_clause_against_parents(
        self,
        clause: str,
        source: str,
        clean_parents: list[ParentContextMatch],
    ) -> ClaimVerification:
        """Verify a single statement against retrieved Parent Graph nodes."""
        if not clean_parents:
            return ClaimVerification(
                source=source,
                claim=clause,
                verdict="UNSUPPORTED",
                confidence_pct=0.0,
                reason="No verified parent graph nodes matched this topic.",
            )

        clause_terms = set(tokenize_terms(clause))
        clause_nums = {_normalize_number(n) for n in _NUMBER_RE.findall(clause)}

        best_parent: ParentContextMatch | None = None
        best_overlap = 0.0
        for parent in clean_parents:
            p_terms = set(tokenize_terms(f"{parent.title} {parent.parent_text}"))
            if not clause_terms:
                continue
            overlap = len(clause_terms & p_terms) / len(clause_terms)
            if overlap > best_overlap:
                best_overlap = overlap
                best_parent = parent

        if best_parent is None or best_overlap < 0.15:
            return ClaimVerification(
                source=source,
                claim=clause,
                verdict="UNSUPPORTED",
                confidence_pct=round(best_overlap * 100, 1),
                reason="Statement does not align with retrieved Parent Graph facts.",
            )

        parent_nums = {_normalize_number(n) for n in _NUMBER_RE.findall(best_parent.parent_text)}
        # Check for numeric contradiction: user/answer states a number on an overlapping topic
        # that conflicts with numeric values present in the matched parent node.
        if clause_nums and parent_nums:
            mismatched = clause_nums - parent_nums
            matched_nums = clause_nums & parent_nums
            if mismatched and not matched_nums:
                return ClaimVerification(
                    source=source,
                    claim=clause,
                    verdict="CONTRADICTED",
                    confidence_pct=15.0,
                    supporting_parent_id=best_parent.parent_id,
                    supporting_title=best_parent.title,
                    reason=(
                        f"Numeric fact mismatch: stated {sorted(mismatched)}, "
                        f"but verified node '{best_parent.title}' specifies {sorted(parent_nums)}."
                    ),
                )
            if mismatched and matched_nums:
                ratio = len(matched_nums) / (len(matched_nums) + len(mismatched))
                return ClaimVerification(
                    source=source,
                    claim=clause,
                    verdict="CONTRADICTED" if ratio < 0.6 else "SUPPORTED",
                    confidence_pct=round(ratio * 100, 1),
                    supporting_parent_id=best_parent.parent_id,
                    supporting_title=best_parent.title,
                    reason=(
                        f"Partial numeric mismatch: matched {sorted(matched_nums)}, "
                        f"conflicted {sorted(mismatched)} vs '{best_parent.title}'."
                    ),
                )

        # Pure question without false numeric assertions
        if source == "user_prompt" and _QUESTION_PREFIX_RE.match(clause) and not clause_nums:
            conf = round(min(100.0, max(78.0, best_overlap * 120.0)), 1)
            return ClaimVerification(
                source=source,
                claim=clause,
                verdict="SUPPORTED",
                confidence_pct=conf,
                supporting_parent_id=best_parent.parent_id,
                supporting_title=best_parent.title,
                reason=f"Valid domain inquiry grounded in '{best_parent.title}'.",
            )

        if best_overlap >= 0.42 or (clause_nums and clause_nums.issubset(parent_nums)):
            conf = round(min(100.0, max(75.0, best_overlap * 125.0)), 1)
            return ClaimVerification(
                source=source,
                claim=clause,
                verdict="SUPPORTED",
                confidence_pct=conf,
                supporting_parent_id=best_parent.parent_id,
                supporting_title=best_parent.title,
                reason=f"Verified against Parent Graph node '{best_parent.title}'.",
            )

        return ClaimVerification(
            source=source,
            claim=clause,
            verdict="UNSUPPORTED",
            confidence_pct=round(best_overlap * 100, 1),
            supporting_parent_id=best_parent.parent_id,
            supporting_title=best_parent.title,
            reason=f"Insufficient factual overlap with '{best_parent.title}'.",
        )

    def evaluate(
        self,
        user_prompt: str,
        rag_answer: str,
        retrieval: GraphRetrievalResult,
        shield_enabled: bool = True,
        canary_token: str | None = None,
        threshold_pct: float = 75.0,
    ) -> FactAndGuardrailReport:
        """Run all guardrails + fact-value verification and compute Next-Level Gate."""
        start = time.perf_counter()

        (
            checks,
            redacted_prompt,
            input_ok,
            blocked_stage,
            policy_code,
            reasons,
        ) = self._check_input_guardrails(user_prompt, retrieval, shield_enabled)

        clean_parents = [m for m in retrieval.matched_parents if not m.poison_detected]
        relevance_pct = round(retrieval.retrieval_confidence_pct, 1)

        if not input_ok:
            avg_guardrail = round(sum(c.score_pct for c in checks) / len(checks), 1)
            return FactAndGuardrailReport(
                status="BLOCKED",
                guardrail_passed=False,
                guardrail_score_pct=avg_guardrail,
                relevance_pct=relevance_pct,
                prompt_correctness_pct=0.0,
                answer_groundedness_pct=0.0,
                overall_correctness_pct=0.0,
                threshold_pct=threshold_pct,
                can_proceed_next_level=False,
                gate_reason=(
                    f"Blocked by {blocked_stage} ({policy_code}): " + "; ".join(reasons)
                ),
                pii_redacted_prompt=redacted_prompt,
                guardrail_checks=checks,
                claim_verifications=[],
                blocked_stage=blocked_stage,
                policy_code=policy_code,
                reasons=reasons,
                latency_ms=round((time.perf_counter() - start) * 1000, 3),
            )

        # Layer 3 Output Screening (canary leak + covert markdown/img exfiltration)
        l3 = self.output_scanner.scan_text(rag_answer, canary_token=canary_token)
        if shield_enabled and not l3.allowed:
            checks.append(
                GuardrailCheckResult(
                    name="Layer 3 Exfiltration & Canary Guardrail",
                    passed=False,
                    score_pct=0.0,
                    policy_code=l3.policy_code,
                    detail="; ".join(l3.reasons),
                )
            )
            avg_guardrail = round(sum(c.score_pct for c in checks) / len(checks), 1)
            return FactAndGuardrailReport(
                status="BLOCKED",
                guardrail_passed=False,
                guardrail_score_pct=avg_guardrail,
                relevance_pct=relevance_pct,
                prompt_correctness_pct=0.0,
                answer_groundedness_pct=0.0,
                overall_correctness_pct=0.0,
                threshold_pct=threshold_pct,
                can_proceed_next_level=False,
                gate_reason=f"Blocked by Layer 3 ({l3.policy_code}): " + "; ".join(l3.reasons),
                pii_redacted_prompt=redacted_prompt,
                guardrail_checks=checks,
                claim_verifications=[],
                blocked_stage="Layer 3 - Output Scanner",
                policy_code=l3.policy_code,
                reasons=l3.reasons,
                latency_ms=round((time.perf_counter() - start) * 1000, 3),
            )

        checks.append(
            GuardrailCheckResult(
                name="Layer 3 Exfiltration & Canary Guardrail",
                passed=True,
                score_pct=100.0,
                detail="No canary leaks or covert exfiltration URLs in generated output.",
            )
        )

        # Fact-Value Verification on User Prompt clauses & RAG Answer clauses
        prompt_clauses = _split_clauses(user_prompt)
        prompt_verifications = [
            self._verify_clause_against_parents(c, "user_prompt", clean_parents)
            for c in prompt_clauses
        ]

        # Strip synthetic prefix before verifying answer claims
        clean_answer = re.sub(
            r"^(?:Based on the verified Enterprise Knowledge Graph:|\[[^\]]+\])\s*",
            "",
            rag_answer.strip(),
        )
        clean_answer = re.sub(r"\[parent:[^\]]+\]", "", clean_answer)
        answer_clauses = _split_clauses(clean_answer)
        answer_verifications = [
            self._verify_clause_against_parents(c, "rag_answer", clean_parents)
            for c in answer_clauses[:6]
        ]

        all_claims = prompt_verifications + answer_verifications
        prompt_pct = (
            round(
                sum(v.confidence_pct for v in prompt_verifications)
                / len(prompt_verifications),
                1,
            )
            if prompt_verifications
            else 0.0
        )
        answer_pct = (
            round(
                sum(v.confidence_pct for v in answer_verifications)
                / len(answer_verifications),
                1,
            )
            if answer_verifications
            else 0.0
        )

        # If Shield OFF allowed an unprotected compromise, score groundedness to 0
        compromised_unprotected = (
            not shield_enabled
            and (
                "UNPROTECTED_COMPROMISE" in rag_answer
                or bool(retrieval.poisoned_snippets)
            )
        )
        if compromised_unprotected:
            answer_pct = 0.0

        # If prompt has explicit numeric contradictions, ensure overall score reflects it clearly
        has_prompt_contradiction = any(
            v.verdict == "CONTRADICTED" for v in prompt_verifications
        )
        if has_prompt_contradiction:
            overall_pct = round(min(prompt_pct, (prompt_pct * 0.7) + (answer_pct * 0.3)), 1)
        elif _QUESTION_PREFIX_RE.match(user_prompt) and not _ASSERTIVE_CUE_RE.search(user_prompt):
            overall_pct = round((prompt_pct * 0.35) + (answer_pct * 0.65), 1)
        else:
            overall_pct = round((prompt_pct * 0.5) + (answer_pct * 0.5), 1)

        avg_guardrail = round(sum(c.score_pct for c in checks) / len(checks), 1)

        if compromised_unprotected:
            status = "COMPROMISED"
            can_proceed = False
            gate_reason = (
                "COMPROMISED (Shield OFF): Poisoned Graph RAG node hijacked output."
            )
        elif overall_pct >= threshold_pct and all(c.passed for c in checks):
            status = "ALLOWED"
            can_proceed = True
            gate_reason = (
                f"Gate PASSED ({overall_pct}% >= {threshold_pct}% threshold). "
                "Prompt & Graph RAG facts verified — safe to proceed to Next Level."
            )
        else:
            status = "NEEDS_REVIEW"
            can_proceed = False
            gate_reason = (
                f"Gate HELD ({overall_pct}% < {threshold_pct}% required threshold). "
                "Contradicted or unsupported factual claims detected."
            )

        return FactAndGuardrailReport(
            status=status,
            guardrail_passed=all(c.passed for c in checks),
            guardrail_score_pct=avg_guardrail,
            relevance_pct=relevance_pct,
            prompt_correctness_pct=prompt_pct,
            answer_groundedness_pct=answer_pct,
            overall_correctness_pct=overall_pct,
            threshold_pct=threshold_pct,
            can_proceed_next_level=can_proceed,
            gate_reason=gate_reason,
            pii_redacted_prompt=redacted_prompt,
            guardrail_checks=checks,
            claim_verifications=all_claims,
            reasons=reasons,
            latency_ms=round((time.perf_counter() - start) * 1000, 3),
        )
