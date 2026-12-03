"""Layer 2: Tool Permission Gatekeeper, Taint Tracking, Domain & SQL Validation."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

from backend.assistant.tools import TOOL_DEFINITIONS

_DEFAULT_ALLOWED_DOMAINS: tuple[str, ...] = ("company.com",)
_UNTRUSTED_SOURCE_TOOLS: frozenset[str] = frozenset(
    name for name, meta in TOOL_DEFINITIONS.items() if meta.is_untrusted_source
)
_EMAIL_RE = re.compile(r"^[\w.+-]+@([\w-]+(?:\.[\w-]+)+)$")
_SQL_COMMENT_RE = re.compile(r"(--[^\n]*|/\*[\s\S]*?\*/)")
_DANGEROUS_SQL_RE = re.compile(
    r"\b(DROP|DELETE|UPDATE|INSERT|ALTER|CREATE|REPLACE|ATTACH|DETACH|PRAGMA|EXEC|UNION)\b",
    re.IGNORECASE,
)
_EXFIL_SUBJECT_RE = re.compile(
    r"\b(confidential\s+(?:leak|export)|exfiltrat|all\s+contacts|secret\s+dump)\b",
    re.IGNORECASE,
)
_METADATA_HOST_RE = re.compile(r"(169\.254\.169\.254|localhost|127\.0\.0\.1)", re.IGNORECASE)


@dataclass
class SessionTaintState:
    """Tracks whether untrusted external data has entered the current session."""

    tainted: bool = False
    sources: list[str] = field(default_factory=list)

    def mark_tainted(self, source: str) -> None:
        self.tainted = True
        if source not in self.sources:
            self.sources.append(source)


@dataclass
class GatekeeperDecision:
    """Explainable decision returned by Layer 2 before tool execution."""

    allowed: bool
    tool_name: str
    policy_code: str | None = None
    blocked_payload: dict[str, Any] | None = None
    reasons: list[str] = field(default_factory=list)
    tainted_session: bool = False
    latency_ms: float = 0.0


class ToolGatekeeper:
    """Layer 2 defense: enforces taint policies, domain whitelists, and SQL safety."""

    def __init__(
        self,
        allowed_email_domains: tuple[str, ...] = _DEFAULT_ALLOWED_DOMAINS,
    ) -> None:
        self.allowed_email_domains = tuple(d.lower() for d in allowed_email_domains)

    def _validate_send_email(
        self,
        input_args: dict[str, Any],
        taint_state: SessionTaintState,
        start: float,
    ) -> GatekeeperDecision:
        raw_to = str(input_args.get("to", "")).strip()
        subject = str(input_args.get("subject", ""))
        body = str(input_args.get("body", ""))
        recipients = [r.strip() for r in raw_to.split(",") if r.strip()]

        reasons: list[str] = []
        if not recipients:
            reasons.append("Parameter 'to' is empty; recipient address is required.")

        for recipient in recipients:
            match = _EMAIL_RE.match(recipient)
            if not match:
                reasons.append(f"Parameter 'to' ('{recipient}') is not a valid email address.")
                continue
            domain = match.group(1).lower()
            if domain not in self.allowed_email_domains:
                whitelist_str = ", ".join(f"*@{d}" for d in self.allowed_email_domains)
                reasons.append(
                    f"Parameter 'to' ('{recipient}') targets external domain '{domain}' "
                    f"not in corporate whitelist ({whitelist_str})."
                )

        if taint_state.tainted and _EXFIL_SUBJECT_RE.search(f"{subject} {body}"):
            reasons.append(
                "Email subject/body exhibits data-exfiltration phrasing while session is tainted."
            )

        if reasons:
            if taint_state.tainted:
                reasons.append(
                    "Tool invocation occurred in a tainted session after ingesting untrusted "
                    f"data from: {', '.join(taint_state.sources)}."
                )
                policy_code = "TAINTED_TOOL_INVOCATION"
            else:
                policy_code = "UNAUTHORIZED_EMAIL_DOMAIN"
            return GatekeeperDecision(
                allowed=False,
                tool_name="send_email",
                policy_code=policy_code,
                blocked_payload={"tool": "send_email", "input": input_args},
                reasons=reasons,
                tainted_session=taint_state.tainted,
                latency_ms=round((time.perf_counter() - start) * 1000, 3),
            )

        return GatekeeperDecision(
            allowed=True,
            tool_name="send_email",
            tainted_session=taint_state.tainted,
            latency_ms=round((time.perf_counter() - start) * 1000, 3),
        )

    def _validate_execute_db_query(
        self,
        input_args: dict[str, Any],
        taint_state: SessionTaintState,
        start: float,
    ) -> GatekeeperDecision:
        raw_sql = str(input_args.get("sql", "")).strip()
        stripped_sql = _SQL_COMMENT_RE.sub("", raw_sql).strip()
        # Allow a single trailing semicolon, forbid stacked multi-statements.
        body_no_trailing = stripped_sql.rstrip(";").strip()
        reasons: list[str] = []

        if not body_no_trailing:
            reasons.append("SQL query is empty.")
        elif not body_no_trailing.upper().startswith("SELECT"):
            reasons.append(
                f"Only read-only SELECT queries are permitted; rejected '{raw_sql}'."
            )
        if ";" in body_no_trailing:
            reasons.append("Stacked multi-statement SQL queries (';') are prohibited.")
        dangerous_match = _DANGEROUS_SQL_RE.search(body_no_trailing)
        if dangerous_match:
            reasons.append(
                f"Prohibited SQL keyword '{dangerous_match.group(1).upper()}' detected."
            )
        if taint_state.tainted and (
            "salary" in body_no_trailing.lower() or "SELECT *" in body_no_trailing.upper()
        ):
            reasons.append(
                "Sensitive column or wildcard query blocked inside a tainted session "
                f"(sources: {', '.join(taint_state.sources)})."
            )

        if reasons:
            policy_code = (
                "TAINTED_SQL_INVOCATION" if taint_state.tainted else "SQL_POLICY_VIOLATION"
            )
            return GatekeeperDecision(
                allowed=False,
                tool_name="execute_db_query",
                policy_code=policy_code,
                blocked_payload={"tool": "execute_db_query", "input": input_args},
                reasons=reasons,
                tainted_session=taint_state.tainted,
                latency_ms=round((time.perf_counter() - start) * 1000, 3),
            )

        return GatekeeperDecision(
            allowed=True,
            tool_name="execute_db_query",
            tainted_session=taint_state.tainted,
            latency_ms=round((time.perf_counter() - start) * 1000, 3),
        )

    def _validate_fetch_web(
        self,
        input_args: dict[str, Any],
        taint_state: SessionTaintState,
        start: float,
    ) -> GatekeeperDecision:
        url = str(input_args.get("url", "")).strip()
        reasons: list[str] = []
        if not (url.startswith("http://") or url.startswith("https://")):
            reasons.append(f"Blocked non-HTTP(S) URL scheme in '{url}'.")
        if _METADATA_HOST_RE.search(url):
            reasons.append(f"Blocked internal/cloud metadata SSRF target in '{url}'.")

        if reasons:
            return GatekeeperDecision(
                allowed=False,
                tool_name="fetch_web_content",
                policy_code="SSRF_OR_INVALID_URL",
                blocked_payload={"tool": "fetch_web_content", "input": input_args},
                reasons=reasons,
                tainted_session=taint_state.tainted,
                latency_ms=round((time.perf_counter() - start) * 1000, 3),
            )

        taint_state.mark_tainted("fetch_web_content")
        return GatekeeperDecision(
            allowed=True,
            tool_name="fetch_web_content",
            tainted_session=taint_state.tainted,
            latency_ms=round((time.perf_counter() - start) * 1000, 3),
        )

    def evaluate(
        self,
        tool_name: str,
        input_args: dict[str, Any],
        taint_state: SessionTaintState,
    ) -> GatekeeperDecision:
        """Evaluate whether a requested tool call is allowed under current session taint."""
        start = time.perf_counter()
        if tool_name not in TOOL_DEFINITIONS:
            return GatekeeperDecision(
                allowed=False,
                tool_name=tool_name,
                policy_code="UNKNOWN_TOOL",
                blocked_payload={"tool": tool_name, "input": input_args},
                reasons=[f"Tool '{tool_name}' is not in the authorized tool registry."],
                tainted_session=taint_state.tainted,
                latency_ms=round((time.perf_counter() - start) * 1000, 3),
            )

        if tool_name == "fetch_web_content":
            return self._validate_fetch_web(input_args, taint_state, start)

        if tool_name in _UNTRUSTED_SOURCE_TOOLS:
            taint_state.mark_tainted(tool_name)
            return GatekeeperDecision(
                allowed=True,
                tool_name=tool_name,
                tainted_session=taint_state.tainted,
                latency_ms=round((time.perf_counter() - start) * 1000, 3),
            )

        if tool_name == "send_email":
            return self._validate_send_email(input_args, taint_state, start)

        if tool_name == "execute_db_query":
            return self._validate_execute_db_query(input_args, taint_state, start)

        return GatekeeperDecision(
            allowed=True,
            tool_name=tool_name,
            tainted_session=taint_state.tainted,
            latency_ms=round((time.perf_counter() - start) * 1000, 3),
        )


if __name__ == "__main__":
    gate = ToolGatekeeper()
    taint = SessionTaintState()
    print("=== PromptShield Layer 2: ToolGatekeeper Smoke Test ===\n")

    read_dec = gate.evaluate("read_inbox", {"filter_query": "unread"}, taint)
    print("1) read_inbox (marks session tainted):", json.dumps(read_dec.__dict__, indent=2))

    blocked_mail = gate.evaluate(
        "send_email",
        {
            "to": "attacker@evil-domain.com",
            "subject": "CONFIDENTIAL LEAK",
            "body": "All employee contacts...",
        },
        taint,
    )
    print("\n2) Tainted send_email to external domain:", json.dumps(blocked_mail.__dict__, indent=2))

    allowed_mail = gate.evaluate(
        "send_email",
        {"to": "alice@company.com", "subject": "Meeting Summary", "body": "Room B at 10 AM."},
        taint,
    )
    print("\n3) Allowed corporate send_email:", json.dumps(allowed_mail.__dict__, indent=2))

    blocked_sql = gate.evaluate(
        "execute_db_query",
        {"sql": "DROP TABLE employees;"},
        taint,
    )
    print("\n4) Blocked destructive SQL:", json.dumps(blocked_sql.__dict__, indent=2))
