"""Capability and enterprise policy for TextForensics.

This module is the single home for claim gating and policy enforcement.
It merges the former ``capability_ledger``, ``capability_policy`` and
``enterprise_policy`` modules; their public names and on-disk formats
are preserved exactly.

- Claim gating: :class:`CapabilityLedger` holds tiered capability claims
  (:class:`EvidenceTier` / :class:`EvidenceLabel` / :class:`EvidenceRef`),
  validated by :func:`validate_claim` and mapped to Trust Map dimensions
  by :func:`ledger_to_trust_dimension`.
- Claim-tier policy: :class:`CapabilityPolicyEngine` evaluates glob-matched
  rules with warn/reject/abstain actions; four prebuilt bundles
  (production, report generation, calibration, minimum viable).
- Enterprise policy: :class:`EnterprisePolicy` documents validated against
  the enterprise-policy JSON Schema, with a Fernet-encrypted monotonic
  revision floor (:class:`PolicyRevisionFloor`) enforced by
  :class:`EnterprisePolicyEngine`. The content-digest recipe exists exactly
  once (:func:`compute_policy_digest`).
"""

from __future__ import annotations

import base64
import contextlib
import fnmatch
import hashlib
import json
import logging
import os
import tempfile
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from enum import Enum
from functools import lru_cache
from importlib.resources import files
from pathlib import Path
from types import MappingProxyType
from typing import Any

from textforensics.trust import TrustDimension, _legacy_dimension_name

logger = logging.getLogger(__name__)

__all__ = [
    "CapabilityClaim",
    "CapabilityLedger",
    "CapabilityPolicy",
    "CapabilityPolicyEngine",
    "EnterprisePolicy",
    "EnterprisePolicyEngine",
    "EvidenceLabel",
    "EvidenceRef",
    "EvidenceTier",
    "PolicyKeyError",
    "PolicyResult",
    "PolicyRevisionFloor",
    "PolicyState",
    "PolicyStateCorruptError",
    "compute_policy_digest",
    "claim_is_expired",
    "create_calibration_policy",
    "create_minimum_viable_policy",
    "create_production_policy",
    "create_report_generation_policy",
    "ledger_to_trust_dimension",
    "validate_claim",
    "validate_enterprise_policy",
]

# ----------------------------------------------------------------------------
# Capability claim gating (was capability_ledger.py)
# ----------------------------------------------------------------------------


class EvidenceTier(Enum):
    READABLE = "readable"  # documented but not machine-verifiable
    TOOL_BACKED = "tool_backed"  # backed by a tool that can re-derive
    VALIDATED = "validated"  # backed by committed, reproducible run artifact


class EvidenceLabel(Enum):
    REPORTED = "reported"  # source finding, not reproduced
    CALCULATED = "calculated"  # architecture-derived estimate
    PROPOSED = "proposed"  # engineering choice to test
    EXECUTED = "executed"  # check actually run and recorded


def _is_known_tier(tier: object) -> bool:
    """Return ``True`` iff `tier` is a genuine :class:`EvidenceTier` member.

    Version-safe membership test, used wherever a claim tier is checked
    at a decision boundary. ``tier in EvidenceTier`` raises ``TypeError``
    on Python < 3.12 for any non-member — the pre-3.12
    ``EnumType.__contains__`` only accepts Enum members (CPython
    gh-88123 changed it in 3.12 to return ``False`` instead; see
    https://docs.python.org/3/library/enum.html, ``EnumType.__contains__``:
    "Before Python 3.12, a ``TypeError`` is raised if a non-Enum-member
    is used in a containment check"). ``isinstance`` is identical on
    every supported Python version and, unlike the 3.12+ ``in``
    operator, does not treat a raw member *value* string such as
    ``"readable"`` as a known tier: only a genuine member counts, so a
    string left by bypassed construction fails closed on all versions
    (``CapabilityClaim.__post_init__`` coerces valid strings at
    construction, so a raw string tier can only exist via bypassed
    construction — exactly the malformed case the guard exists for).
    """
    return isinstance(tier, EvidenceTier)


@dataclass(slots=True)
class EvidenceRef:
    """Reference to evidence backing a claim."""

    label: EvidenceLabel
    tier: EvidenceTier
    artifact: str  # path or run ID
    detail: str | None = None


@dataclass(slots=True)
class CapabilityClaim:
    """A single capability claim."""

    detector_id: str
    capability: str  # e.g. "language_coverage.en", "length_robustness.medium"
    tier: EvidenceTier
    evidence: list[EvidenceRef] = field(default_factory=list)
    valid_until: str | None = None  # ISO date when this claim expires

    def __post_init__(self) -> None:
        # S22/§4.2.2 item 1: unsupported tiers are rejected at ingestion,
        # never satisfied by a fail-open default downstream. A plain
        # string naming a known tier is coerced to the enum member.
        try:
            object.__setattr__(self, "tier", EvidenceTier(self.tier))
        except ValueError as exc:
            raise ValueError(f"Unsupported evidence tier {self.tier!r}.") from exc


def _parse_valid_until(value: str | None) -> date | None:
    """Parse an ISO ``valid_until`` value to a date, or ``None``.

    Returns ``None`` for an absent value and for an unparseable value
    (callers treat unparseable as expired — fail closed).
    """
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        return date.fromisoformat(text)
    except ValueError:
        pass
    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        return None


def _coerce_today(today: date | datetime | None) -> date | None:
    """Normalize a supplied clock value to a ``date`` (or ``None``).

    A naive ``datetime`` is treated as UTC; an aware one is converted
    to UTC first. ``None`` means "use the real today" at the call site.
    """
    if today is None:
        return None
    if isinstance(today, datetime):
        moment = today if today.tzinfo is not None else today.replace(tzinfo=UTC)
        return moment.astimezone(UTC).date()
    return today


def _resolver_verifies(resolver: Any | None, ref: EvidenceRef) -> bool:
    """Return ``True`` iff ``resolver`` confirms ``ref``'s artifact.

    The resolver is a callable ``artifact -> bool`` or a mapping
    ``artifact -> bool``; a ``None`` resolver means existence is
    unchecked (a documented limitation — see
    :func:`_claim_is_effective`). A resolver that raises is treated as
    "not verified" (fail closed) rather than letting the exception
    decide the claim.
    """
    if resolver is None:
        return True
    try:
        if callable(resolver):
            return bool(resolver(ref.artifact))
        return bool(resolver.get(ref.artifact, False))
    except Exception:  # pragma: no cover - defensive fail-closed
        return False


def claim_is_expired(claim: CapabilityClaim, *, today: date | datetime | None = None) -> bool:
    """Check whether a capability claim has expired.

    Args:
        claim: Claim whose last valid day is ``valid_until``, inclusive.
        today: Comparison date or datetime interpreted in UTC. Defaults to
            the current local date.

    Returns:
        Whether the comparison date falls after the last valid day or the
        expiry could not be parsed. An absent expiry never expires.
    """
    if claim.valid_until is None:
        return False
    expiry = _parse_valid_until(claim.valid_until)
    if expiry is None:
        return True
    return (_coerce_today(today) or date.today()) > expiry


def _claim_is_effective(
    claim: CapabilityClaim,
    *,
    today: date | datetime | None = None,
    evidence_resolver: Any | None = None,
) -> bool:
    """Return ``True`` iff the claim is currently effective.

    The full capability-eligibility model (audit W2, S04), decided at
    this ONE choke point — every supported/validated predicate and
    policy evaluation in the codebase agrees with it because they all
    read it through :meth:`CapabilityLedger.get`,
    :meth:`CapabilityLedger.enforce`,
    :func:`ledger_to_trust_dimension` or
    :meth:`CapabilityPolicyEngine.evaluate`:

    * the claim is not expired (``valid_until`` is its last valid day,
      inclusive; unparseable expiry fails closed); and
    * when the claim tier is ``VALIDATED``, at least one of its
      evidence references is labelled ``EXECUTED`` — an unexpired
      ``VALIDATED`` claim WITHOUT executed evidence does NOT authorize
      calibrated output and does NOT raise a Trust Map dimension to
      ``supported``; and
    * when an evidence resolver is supplied, at least one
      ``EXECUTED`` reference must resolve through it (the referenced
      artifact exists and its provenance verifies). Without a
      resolver the existence check is skipped — a documented
      limitation, not a verification.

    ``READABLE`` and ``TOOL_BACKED`` claims require no evidence count
    at this boundary (a bare documented claim is still a claim); their
    diagnostic validation (:func:`validate_claim`) still flags empty
    evidence. ``today`` accepts a ``date`` or ``datetime`` (UTC date).
    """
    # S22/§4.2.2 item 1: an unsupported tier is never effective,
    # whatever it claims.
    if not _is_known_tier(claim.tier):
        return False
    if claim_is_expired(claim, today=today):
        return False
    if claim.tier != EvidenceTier.VALIDATED:
        return True
    executed = [ref for ref in claim.evidence if ref.label == EvidenceLabel.EXECUTED]
    if not executed:
        return False
    if evidence_resolver is None:
        return True
    return any(_resolver_verifies(evidence_resolver, ref) for ref in executed)


class CapabilityLedger:
    """Mechanical claim gating for detector capabilities.

    Effectiveness view (``get`` / ``is_validated`` / ``enforce``)
    versus registry view (:meth:`claims` / :meth:`to_dict`):

    * The registry view lists every registered claim, including
      expired ones and ineffective ones — the ledger stays an honest
      record of what was registered and when it expires.
    * The effectiveness view returns only claims that are *currently
      effective* under the full eligibility model
      (:func:`_claim_is_effective`): not expired, and a ``VALIDATED``
      claim carries at least one ``EXECUTED`` evidence reference (and,
      when the ledger has an evidence resolver, at least one
      ``EXECUTED`` reference that resolves through it). An expired or
      evidence-less ``VALIDATED`` claim is therefore not ``validated``
      anywhere: not in :func:`mcp_tools.capability_check` (which reads
      :meth:`get`), not in :meth:`enforce` (the CLI-equivalent path),
      and not in the Trust Map mapping. This is the W2 adjudication
      of the audit's S04 finding: eligibility is decided here, at the
      shared source, never by patching one wrapper's boolean.

    Duplicate registration: the LATEST registration for a
    detector+capability replaces the earlier one as the current claim
    (``_find`` returns the last match); earlier registrations stay in
    the registry history (:meth:`claims` / :meth:`to_dict`) but never
    decide effectiveness.

    Evidence resolver: pass ``evidence_resolver`` (a callable
    ``artifact -> bool`` or a mapping ``artifact -> bool``) to verify
    that ``EXECUTED`` references point at real, provenance-checked
    artifacts. Without a resolver the existence check is skipped —
    a documented limitation. The resolver is consulted only for
    ``VALIDATED`` claims, only at the effectiveness boundary.

    Expiry semantics: ``valid_until`` is the last day the claim is
    valid (inclusive). A claim is expired when today is after
    ``valid_until``. An unparseable ``valid_until`` is treated as
    expired (fail closed).
    """

    def __init__(self, evidence_resolver: Any | None = None):
        """Create an empty capability ledger.

        Args:
            evidence_resolver: Optional callable or mapping from artifact
                references to verification results for executed evidence.
        """
        self._claims: dict[str, list[CapabilityClaim]] = {}
        self._evidence_resolver = evidence_resolver

    def register(self, claim: CapabilityClaim) -> list[str]:
        """Register a capability claim.

        Registration preserves history and makes the supplied claim current
        for its detector and capability. Logs any diagnostic issues.

        Args:
            claim: Claim to store, including claims with diagnostic issues.

        Returns:
            Issues from :func:`validate_claim`, or an empty list.
        """
        issues = validate_claim(claim)
        if issues:
            logger.warning(
                "Registering capability claim %s/%s with issues: %s",
                claim.detector_id,
                claim.capability,
                "; ".join(issues),
            )
        if claim.detector_id not in self._claims:
            self._claims[claim.detector_id] = []
        self._claims[claim.detector_id].append(claim)
        return issues

    def claims(self) -> dict[str, list[CapabilityClaim]]:
        """List the complete registration history.

        Returns:
            A new mapping from detector IDs to new lists containing the
            original claim objects in registration order.
        """
        return {det_id: list(claims) for det_id, claims in self._claims.items()}

    def _find(self, detector_id: str, capability: str) -> CapabilityClaim | None:
        """Return the current registered claim, regardless of effectiveness.

        The LATEST registration wins: duplicate claims are replaced,
        not first-ever-wins.
        """
        claims = self._claims.get(detector_id, [])
        for c in reversed(claims):
            if c.capability == capability:
                return c
        return None

    def get(
        self,
        detector_id: str,
        capability: str,
        *,
        today: date | datetime | None = None,
    ) -> CapabilityClaim | None:
        """Retrieve the current effective claim for a capability.

        Args:
            detector_id: Registered detector identifier.
            capability: Exact capability name.
            today: Optional comparison date or datetime interpreted in UTC.

        Returns:
            The latest claim if effective, or ``None``. Use :meth:`claims`
            to inspect the full registration history.
        """
        claim = self._find(detector_id, capability)
        if claim is None or not _claim_is_effective(
            claim, today=today, evidence_resolver=self._evidence_resolver
        ):
            return None
        return claim

    def is_validated(
        self,
        detector_id: str,
        capability: str,
        *,
        today: date | datetime | None = None,
    ) -> bool:
        """Check whether the current claim has effective validated evidence.

        Args:
            detector_id: Registered detector identifier.
            capability: Exact capability name.
            today: Optional comparison date or datetime interpreted in UTC.

        Returns:
            Whether the current effective claim has tier ``VALIDATED``.
        """
        claim = self.get(detector_id, capability, today=today)
        return claim is not None and claim.tier == EvidenceTier.VALIDATED

    def enforce(
        self,
        detector_id: str,
        capability: str,
        *,
        today: date | datetime | None = None,
    ) -> CapabilityClaim:
        """Require a currently effective claim for a capability.

        Args:
            detector_id: Registered detector identifier.
            capability: Exact capability name.
            today: Optional comparison date or datetime interpreted in UTC.

        Returns:
            The current effective claim at its registered evidence tier.

        Raises:
            ValueError: The claim is absent or ineffective.
        """
        claim = self._find(detector_id, capability)
        if claim is None:
            raise ValueError(
                f"No capability claim for {detector_id}/{capability}. "
                f"Register a claim before using this capability."
            )
        if not _claim_is_effective(claim, today=today, evidence_resolver=self._evidence_resolver):
            if claim_is_expired(claim, today=today):
                raise ValueError(
                    f"Capability claim for {detector_id}/{capability} expired on "
                    f"{claim.valid_until}. Register a current claim before "
                    f"using this capability."
                )
            raise ValueError(
                f"Capability claim for {detector_id}/{capability} is not "
                f"currently effective: a VALIDATED claim requires at "
                f"least one EXECUTED evidence reference (verified, when "
                f"an evidence resolver is configured). Register a "
                f"validated claim before using this capability."
            )
        return claim

    def to_dict(self) -> dict[str, Any]:
        """Serialize registered claims.

        Returns:
            A JSON-compatible ledger v1 mapping with the registration
            history and a fresh UTC timestamp.
        """
        return {
            "schema": "textforensics.capability-ledger/v1",
            "generated_at_utc": datetime.now(UTC).isoformat(),
            "claims": {
                det_id: [
                    {
                        "capability": c.capability,
                        "tier": c.tier.value,
                        "evidence": [
                            {
                                "label": e.label.value,
                                "tier": e.tier.value,
                                "artifact": e.artifact,
                                "detail": e.detail,
                            }
                            for e in c.evidence
                        ],
                        "valid_until": c.valid_until,
                    }
                    for c in claims
                ]
                for det_id, claims in self._claims.items()
            },
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CapabilityLedger:
        """Rebuild a ledger by registering its serialized claims.

        Args:
            data: Ledger mapping from :meth:`to_dict`. An absent ``claims``
                field produces an empty ledger.

        Returns:
            A new ledger without an attached evidence resolver.

        Raises:
            KeyError: A claim or evidence reference omits a required field.
            ValueError: An evidence label or tier is unknown.
        """
        ledger = cls()
        for det_id, claims in data.get("claims", {}).items():
            for c in claims:
                claim = CapabilityClaim(
                    detector_id=det_id,
                    capability=c["capability"],
                    tier=EvidenceTier(c["tier"]),
                    evidence=[
                        EvidenceRef(
                            label=EvidenceLabel(e["label"]),
                            tier=EvidenceTier(e["tier"]),
                            artifact=e["artifact"],
                            detail=e.get("detail"),
                        )
                        for e in c.get("evidence", [])
                    ],
                    valid_until=c.get("valid_until"),
                )
                ledger.register(claim)
        return ledger


def validate_claim(claim: CapabilityClaim, *, today: date | datetime | None = None) -> list[str]:
    """Check a capability claim for diagnostic issues.

    Args:
        claim: Capability claim and its evidence references.
        today: Optional comparison date or datetime interpreted in UTC.

    Returns:
        Messages for missing evidence, missing executed evidence at tier
        ``VALIDATED``, or expiry. An empty list means no issues were found.
        Use :meth:`CapabilityLedger.get` to check effectiveness.
    """
    issues = []
    if not claim.evidence:
        issues.append(
            f"No evidence for claim {claim.detector_id}/{claim.capability}. "
            f"Every claim must carry at least one evidence reference."
        )
    if claim.tier == EvidenceTier.VALIDATED:
        has_executed = any(e.label == EvidenceLabel.EXECUTED for e in claim.evidence)
        if not has_executed:
            issues.append(
                f"VALIDATED claim {claim.detector_id}/{claim.capability} "
                f"requires at least one EXECUTED evidence reference."
            )
    if claim_is_expired(claim, today=today):
        issues.append(
            f"Claim {claim.detector_id}/{claim.capability} expired on {claim.valid_until}."
        )
    return issues


def ledger_to_trust_dimension(
    ledger: CapabilityLedger,
    detector_id: str,
    capability_prefix: str,
    *,
    today: date | datetime | None = None,
) -> TrustDimension:
    """Map a detector's capability claims to one Trust Map dimension.

    Only the latest registration for each capability can contribute. A
    ``VALIDATED`` claim requires executed evidence, which must resolve when
    the ledger has an evidence resolver.

    Args:
        ledger: Registry holding the detector's capability claims.
        detector_id: Registered detector identifier.
        capability_prefix: Literal prefix used to select capability names.
        today: Optional comparison date or datetime interpreted in UTC.

    Returns:
        A dimension with the evidence references and scope limitations.
        Effective ``VALIDATED`` claims yield ``supported``. Effective
        ``TOOL_BACKED`` or ``READABLE`` claims yield ``partial``. Without
        an effective claim the dimension is ``unknown``.
    """
    claims = ledger._claims.get(detector_id, [])
    relevant = [c for c in claims if c.capability.startswith(capability_prefix)]
    # Latest registration per capability wins (same rule as _find).
    latest_by_capability: dict[str, CapabilityClaim] = {}
    for claim in relevant:
        latest_by_capability[claim.capability] = claim
    current = list(latest_by_capability.values())
    effective = [
        c
        for c in current
        if _claim_is_effective(c, today=today, evidence_resolver=ledger._evidence_resolver)
    ]

    if not relevant:
        return TrustDimension(
            dimension=_legacy_dimension_name(capability_prefix),
            state="unknown",
            reason=(
                f"No capability claims registered for {detector_id} "
                f"under prefix '{capability_prefix}'."
            ),
        )

    if not effective:
        return TrustDimension(
            dimension=_legacy_dimension_name(capability_prefix),
            state="unknown",
            reason=(
                f"Capability claims for {detector_id} under prefix "
                f"'{capability_prefix}' exist but none is currently "
                f"effective (expired, or VALIDATED without executed "
                f"evidence)."
            ),
            limitations=[
                f"Claim for {c.capability} expires {c.valid_until}."
                for c in relevant
                if c.valid_until
            ],
        )

    has_validated = any(c.tier == EvidenceTier.VALIDATED for c in effective)
    has_tool_backed = any(c.tier == EvidenceTier.TOOL_BACKED for c in effective)
    has_known_tier = any(_is_known_tier(c.tier) for c in effective)

    if has_validated:
        state = "supported"
        reason = f"Capability '{capability_prefix}' for {detector_id} has VALIDATED-tier evidence."
    elif has_tool_backed:
        state = "partial"
        reason = (
            f"Capability '{capability_prefix}' for {detector_id} is "
            f"TOOL_BACKED but not yet VALIDATED."
        )
    elif has_known_tier:
        state = "partial"
        reason = (
            f"Capability '{capability_prefix}' for {detector_id} is "
            f"only READABLE (documented but not machine-verifiable)."
        )
    else:
        return TrustDimension(
            dimension=_legacy_dimension_name(capability_prefix),
            state="unknown",
            reason=(
                f"Capability claims for {detector_id} under prefix "
                f"'{capability_prefix}' carry no recognised evidence tier."
            ),
        )

    evidence_refs = []
    limitations = []
    for c in effective:
        for e in c.evidence:
            evidence_refs.append(e.artifact)
        if c.valid_until:
            limitations.append(f"Claim for {c.capability} expires {c.valid_until}.")

    dimension_name = _legacy_dimension_name(capability_prefix)
    return TrustDimension(
        dimension=dimension_name,
        state=state,
        reason=reason,
        evidence_refs=evidence_refs,
        limitations=limitations,
    )


# ----------------------------------------------------------------------------
# Claim-tier policy engine (was capability_policy.py)
# ----------------------------------------------------------------------------

# NOTE: CapabilityLedger lives in this module now; no TYPE_CHECKING import
# is needed (annotations are strings under `from __future__ import annotations`).


class PolicyResult:
    """Result of a policy evaluation."""

    def __init__(
        self,
        passed: bool,
        rule_id: str,
        message: str,
        missing_claims: list[str] = None,
        evidence_gaps: list[str] = None,
    ):
        self.passed = passed
        self.rule_id = rule_id
        self.message = message
        self.missing_claims = missing_claims or []
        self.evidence_gaps = evidence_gaps or []

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "rule_id": self.rule_id,
            "message": self.message,
            "missing_claims": self.missing_claims,
            "evidence_gaps": self.evidence_gaps,
        }


@dataclass(frozen=True, slots=True)
class CapabilityPolicy:
    """A policy requiring specific capability claims.

    Attributes:
        rule_id: Unique identifier for this policy rule.
        description: Human-readable description.
        detector_pattern: Optional pattern to match detector IDs (glob-style).
        required_capabilities: List of (capability_name, min_tier) tuples.
        action_on_failure: "warn", "reject", or "abstain"
    """

    rule_id: str
    description: str
    required_capabilities: list[tuple[str, str]]  # [(capability, min_tier)]
    detector_pattern: str = "*"
    action_on_failure: str = "reject"  # "warn", "reject", "abstain"

    def __post_init__(self) -> None:
        # S22/§4.2.2 item 1: an unknown required tier must fail closed
        # at ingestion, never satisfy every claim through a -1 default.
        for _capability, min_tier in self.required_capabilities:
            if not isinstance(min_tier, str) or min_tier.lower() not in {
                "readable",
                "tool_backed",
                "validated",
            }:
                raise ValueError(f"Unsupported required tier {min_tier!r}.")
        if not isinstance(self.detector_pattern, str) or not self.detector_pattern:
            raise ValueError("detector_pattern must be a non-empty string.")
        if self.action_on_failure not in ("warn", "reject", "abstain"):
            raise ValueError(f"Invalid action_on_failure: {self.action_on_failure}")


class CapabilityPolicyEngine:
    """Evaluates capability claims against policy rules."""

    def __init__(self):
        self.policies: list[CapabilityPolicy] = []

    def add_policy(self, policy: CapabilityPolicy) -> None:
        """Add a policy rule to the engine."""
        if policy.action_on_failure not in ("warn", "reject", "abstain"):
            raise ValueError(f"Invalid action_on_failure: {policy.action_on_failure}")
        self.policies.append(policy)

    def evaluate(
        self,
        ledger: CapabilityLedger,
        detector_id: str,
        operation: str = "use",
        *,
        today: date | datetime | None = None,
    ) -> list[PolicyResult]:
        """Evaluate all applicable policies for a detector operation.

        Returns list of PolicyResult objects, one per matching policy.
        Claims are read through :meth:`CapabilityLedger.get`, so the
        full eligibility model (:func:`_claim_is_effective`) applies:
        an expired or evidence-less ``VALIDATED`` claim counts as
        missing, never as satisfying a ``validated+`` rule.
        """

        results: list[PolicyResult] = []

        for policy in self.policies:
            # Check if policy applies to this detector
            if not self._matches_pattern(detector_id, policy.detector_pattern):
                continue

            missing = []
            gaps = []

            for capability, min_tier_str in policy.required_capabilities:
                claim = ledger.get(detector_id, capability, today=today)
                if claim is None:
                    missing.append(f"{capability} (required: {min_tier_str}+)")
                    continue

                # Check tier meets minimum. An unknown required tier or
                # an unknown claim tier fails closed (S22/§4.2.2 item 1):
                # it is recorded as a gap, never satisfied by default.
                tier_order = {
                    "readable": 0,
                    "tool_backed": 1,
                    "validated": 2,
                }
                claim_tier = claim.tier.value if hasattr(claim.tier, "value") else str(claim.tier)
                min_tier = min_tier_str.lower() if isinstance(min_tier_str, str) else ""

                if min_tier not in tier_order:
                    gaps.append(
                        f"{capability}: required tier {min_tier_str!r} is not a "
                        "recognised evidence tier; requirement cannot be verified"
                    )
                elif tier_order.get(claim_tier, -1) < tier_order[min_tier]:
                    gaps.append(f"{capability}: claim tier={claim_tier}, required={min_tier}+")

            passed = len(missing) == 0 and len(gaps) == 0
            action = "PASS" if passed else policy.action_on_failure.upper()

            result = PolicyResult(
                passed=passed,
                rule_id=policy.rule_id,
                message=f"[{action}] {policy.description}",
                missing_claims=missing,
                evidence_gaps=gaps,
            )
            results.append(result)

        return results

    def _matches_pattern(self, detector_id: str, pattern: str) -> bool:
        """Glob-style pattern matching (S22/§4.2.2 item 1).

        Proper glob semantics via :func:`fnmatch.fnmatchcase`: ``*``
        matches any run of characters anywhere in the pattern (including
        interior positions such as ``vendor/*-v1``), ``?`` matches one
        character, and ``[...]`` matches a character class. Matching is
        case-sensitive: detector IDs are exact identifiers.
        """
        return fnmatch.fnmatchcase(detector_id, pattern)


def create_production_policy() -> CapabilityPolicyEngine:
    """Create a policy engine for production use.

    Requires VALIDATED claims for core capabilities.
    """
    engine = CapabilityPolicyEngine()
    engine.add_policy(
        CapabilityPolicy(
            rule_id="prod-language-coverage",
            description="Production use requires VALIDATED language coverage claim",
            detector_pattern="*",
            required_capabilities=[("language_coverage", "validated")],
            action_on_failure="reject",
        )
    )
    engine.add_policy(
        CapabilityPolicy(
            rule_id="prod-length-robustness",
            description="Production use requires TOOL_BACKED length robustness",
            detector_pattern="*",
            required_capabilities=[("length_robustness", "tool_backed")],
            action_on_failure="warn",
        )
    )
    engine.add_policy(
        CapabilityPolicy(
            rule_id="prod-domain-accuracy",
            description="Production use requires TOOL_BACKED domain accuracy",
            detector_pattern="*",
            required_capabilities=[("domain_accuracy", "tool_backed")],
            action_on_failure="warn",
        )
    )
    return engine


def create_report_generation_policy() -> CapabilityPolicyEngine:
    """Create a policy engine for report generation.

    Ensures reports have minimum trust backing.
    """
    engine = CapabilityPolicyEngine()
    engine.add_policy(
        CapabilityPolicy(
            rule_id="report-trust-map",
            description="Report generation requires trust map claims",
            detector_pattern="*",
            required_capabilities=[("trust_map_generation", "tool_backed")],
            action_on_failure="abstain",
        )
    )
    return engine


def create_calibration_policy() -> CapabilityPolicyEngine:
    """Create a policy engine for calibrated probability outputs.

    Ensures calibrated outputs have EXECUTED evidence.
    """
    engine = CapabilityPolicyEngine()
    engine.add_policy(
        CapabilityPolicy(
            rule_id="cal-probability-output",
            description="Calibrated AI probability requires EXECUTED calibration evidence",
            detector_pattern="*",
            required_capabilities=[("probability_calibration", "validated")],
            action_on_failure="reject",
        )
    )
    return engine


def create_minimum_viable_policy() -> CapabilityPolicyEngine:
    """Create a minimal policy for basic operation.

    Requires READABLE claims as documentation.
    """
    engine = CapabilityPolicyEngine()
    engine.add_policy(
        CapabilityPolicy(
            rule_id="min-documentation",
            description="All detectors must have documented claims",
            detector_pattern="*",
            required_capabilities=[
                ("language_coverage", "readable"),
                ("length_robustness", "readable"),
            ],
            action_on_failure="warn",
        )
    )
    return engine


# ----------------------------------------------------------------------------
# Enterprise policy + revision floor (was enterprise_policy.py)
# ----------------------------------------------------------------------------


def _deep_freeze_policy_value(value: Any) -> Any:
    """Recursively copy a JSON-like value into immutable containers.

    Mappings become :class:`~types.MappingProxyType`, sequences become
    tuples. The result shares no mutable structure with its input, so
    mutating a constructor argument after construction cannot change a
    frozen policy, and mutating a returned mapping raises
    :class:`TypeError` instead of silently changing admitted content
    while the stored digest stays unchanged (S22/§4.2.2 item 3).
    """
    if isinstance(value, Mapping):
        return MappingProxyType(
            {key: _deep_freeze_policy_value(item) for key, item in value.items()}
        )
    if isinstance(value, (list, tuple)):
        return tuple(_deep_freeze_policy_value(item) for item in value)
    if isinstance(value, (set, frozenset)):
        return frozenset(_deep_freeze_policy_value(item) for item in value)
    return value


def _deep_thaw_policy_value(value: Any) -> Any:
    """Recursively convert frozen containers back to plain JSON values."""
    if isinstance(value, Mapping):
        return {key: _deep_thaw_policy_value(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_deep_thaw_policy_value(item) for item in value]
    if isinstance(value, frozenset):
        return [_deep_thaw_policy_value(item) for item in sorted(value, key=repr)]
    return value


def _validate_policy_rules(rules: Any) -> list[str]:
    """Validate enterprise rule shapes; returns error strings (empty = valid).

    Every rule must be a mapping with non-empty ``id``/``description``/
    ``scope`` and an ``action`` in the known set. An unknown action
    must never fall through to status ``ok`` (S22/§4.2.2 item 3).
    ``conditions``, when present, must be a mapping.
    """
    errors: list[str] = []
    if not isinstance(rules, (list, tuple)):
        return ["rules must be a list of rule objects."]
    for index, rule in enumerate(rules):
        where = f"rules[{index}]"
        if not isinstance(rule, Mapping):
            errors.append(f"{where} must be an object.")
            continue
        for field_name in ("id", "description", "scope"):
            value = rule.get(field_name)
            if not isinstance(value, str) or not value.strip():
                errors.append(f"{where}.{field_name} must be a non-empty string.")
        action = rule.get("action")
        if action not in ("enforce", "warn", "log", "disable"):
            errors.append(
                f"{where}.action must be one of 'enforce', 'warn', 'log', 'disable'; "
                f"got {action!r}."
            )
        conditions = rule.get("conditions")
        if conditions is not None and not isinstance(conditions, Mapping):
            errors.append(f"{where}.conditions must be an object when present.")
    return errors


def compute_policy_digest(policy: EnterprisePolicy) -> str:
    """Compute a SHA-256 digest of the policy's revision, settings, and rules.

    The digest is the canonical integrity check.  It is deterministic: the
    same logical content always yields the same hash regardless of the
    ``digest`` field's current value.

    Rule ``conditions`` are part of the digested content (S22/§4.2.2
    item 2): a rule carrying a non-empty ``conditions`` mapping hashes
    differently from the same rule without it, so changing conditions
    can never leave the digest equal. An absent ``conditions`` and an
    empty ``conditions`` mapping digest identically, so policies that
    never carried conditions keep their historical digest.
    """
    rule_blobs = []
    for r in policy.rules:
        entry: dict[str, Any] = {
            "id": r["id"],
            "description": r["description"],
            "action": r["action"],
            "scope": r["scope"],
        }
        conditions = r.get("conditions")
        if isinstance(conditions, Mapping) and conditions:
            entry["conditions"] = _deep_thaw_policy_value(conditions)
        rule_blobs.append(entry)
    blob = json.dumps(
        {
            "revision": policy.revision,
            "settings": _deep_thaw_policy_value(policy.settings),
            "rules": rule_blobs,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


@lru_cache(maxsize=4)
def _load_enterprise_policy_schema() -> dict[str, Any]:
    resource = files("textforensics").joinpath("schemas", "enterprise-policy.schema.json")
    return json.loads(resource.read_text(encoding="utf-8"))


def validate_enterprise_policy(policy: dict[str, Any]) -> list[str]:
    """Validate a policy dictionary against the enterprise-policy JSON schema.

    Args:
        policy: Serialized enterprise policy to validate.

    Returns:
        Validation errors, or an empty list for a valid policy.

    Raises:
        RuntimeError: The optional JSON Schema validator is unavailable.
    """
    from .schema import _VALIDATOR_REQUIRED, _get_validator

    try:
        from jsonschema.exceptions import SchemaError
    except ImportError as exc:
        raise RuntimeError(_VALIDATOR_REQUIRED) from exc

    schema = _load_enterprise_policy_schema()
    try:
        validator = _get_validator(schema)
    except SchemaError:
        return ["The enterprise policy schema itself is invalid"]

    errors = sorted(validator.iter_errors(policy), key=lambda e: list(e.path))
    return [f"{'.'.join(str(p) for p in err.path)}: {err.message}" for err in errors]


@dataclass(frozen=True, slots=True)
class EnterprisePolicy:
    """An enterprise policy document.

    Attributes:
        revision: Non-negative monotonic revision number.
        digest: SHA-256 hex digest of the policy content.
        settings: Arbitrary settings dictionary.
        rules: List of enterprise rule dictionaries.
    """

    revision: int
    digest: str
    settings: dict[str, Any]
    rules: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        # Deep-thawed copies: mutating the returned dicts must never
        # reach back into the frozen policy (S22/§4.2.2 item 3).
        return {
            "revision": self.revision,
            "digest": self.digest,
            "settings": _deep_thaw_policy_value(self.settings),
            "rules": _deep_thaw_policy_value(self.rules),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EnterprisePolicy:
        revision = int(data["revision"])
        digest = str(data.get("digest", ""))
        settings = dict(data.get("settings", {}))
        rules = [dict(r) for r in data.get("rules", [])]
        return cls(revision=revision, digest=digest, settings=settings, rules=rules)

    def __post_init__(self) -> None:
        if self.revision < 0:
            raise ValueError("Policy revision must be non-negative")
        if self.digest and len(self.digest) != 64:
            raise ValueError("Policy digest must be a 64-character hex string")
        # S22/§4.2.2 item 3: one validated shape for every rule, at
        # every construction path — an unknown action or a malformed
        # rule can never be constructed into an admitted-looking policy.
        errors = _validate_policy_rules(self.rules)
        if errors:
            raise ValueError("; ".join(errors))
        if not isinstance(self.settings, Mapping):
            raise ValueError("Policy settings must be an object.")
        # Deep-freeze copies: the frozen dataclass alone does not stop
        # nested mutation (policy.rules[0]['action'] = ... changed
        # admitted content while the stored digest stayed unchanged).
        # After this, mutating constructor inputs, returned mappings,
        # or nested lists either fails or cannot affect the policy.
        object.__setattr__(self, "settings", _deep_freeze_policy_value(dict(self.settings)))
        object.__setattr__(self, "rules", _deep_freeze_policy_value(list(self.rules)))


@dataclass
class PolicyState:
    """Persisted state for the revision floor mechanism."""

    floor_revision: int = 0
    floor_digest: str = ""
    history: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "floor_revision": self.floor_revision,
            "floor_digest": self.floor_digest,
            "history": self.history,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PolicyState:
        return cls(
            floor_revision=int(data.get("floor_revision", 0)),
            floor_digest=str(data.get("floor_digest", "")),
            history=list(data.get("history", [])),
        )


class PolicyStateCorruptError(ValueError):
    """Raised when a persisted revision-floor state file exists but cannot
    be decrypted or parsed (tampered ciphertext, wrong key, truncated file,
    or malformed JSON).

    Fail closed: the floor must never silently reset to revision 0, which
    would let any policy re-base the floor and defeat anti-rollback. Only a
    MISSING state file yields defaults; a present-but-unreadable one is an
    error the operator must resolve explicitly. Subclasses :class:`ValueError`
    so CLI entry points report it as a clean ``error: ...`` instead of a
    traceback.
    """


class PolicyKeyError(ValueError):
    """Raised when an existing policy key file is not a valid Fernet key.

    A fresh key is never generated over an existing key file: the operator
    must delete or replace the file explicitly, otherwise the old encrypted
    state would become undecryptable. Subclasses :class:`ValueError` so CLI
    entry points report it as a clean ``error: ...`` instead of a traceback.
    """


@contextlib.contextmanager
def _policy_floor_lock(state_path: Path) -> Iterator[None]:
    """Serialize policy-floor reads/writes across local processes.

    A separate lock file (``<state_path>.lock``) avoids changing the
    state contents merely to lock it. The lock file intentionally
    persists; deleting lock files can introduce a race with another
    process waiting on the same inode/handle. Same shape as the
    provenance ledger's lock (``ledger._ledger_lock``): ``fcntl.flock``
    on POSIX, ``msvcrt.locking`` on Windows. Every floor transaction
    (key initialization, reload, check, advance, persist) runs inside
    this lock, so two instances — in one process or two — can never
    interleave a stale read with another instance's commit (audit
    W4/S02). The lock is per state path; a state path and its key path
    are one pair (the defaults live in the same directory), so key
    creation under this lock is exclusive too.
    """
    state_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = Path(str(state_path) + ".lock")
    handle = lock_path.open("a+b")
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"\0")
                handle.flush()
                os.fsync(handle.fileno())
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        handle.close()


class PolicyRevisionFloor:
    """Tracks and enforces a monotonic revision floor with encrypted persistence.

    Rejection-rejector guarantees:
    1. **No rollback** – a policy with ``revision < floor`` is rejected.
    2. **No same-revision drift** – a policy with ``revision == floor`` and a
       different digest is rejected (content changed at same revision number).
    3. **Monotonic advance** – the floor advances only when a higher revision
       is accepted.

    Transactionality (audit W4/S02): every reload/check/advance/persist
    runs under an interprocess lock on ``<state_path>.lock``, and the
    persisted state is re-read while locked — so a stale instance (one
    that loaded the floor before another instance advanced it) checks
    against the disk floor, never its snapshot, and can never lower
    the floor. :meth:`check_and_advance` holds the lock across the
    check and the commit as one transaction. A new state is persisted
    before it is published to memory, so a failed write never claims
    an un-persisted advance.

    State is persisted encrypted with Fernet to a configurable path.
    """

    def __init__(
        self,
        state_path: Path | None = None,
        key: bytes | None = None,
        key_path: Path | None = None,
    ) -> None:
        # Lazy import cryptography for enterprise features
        try:
            from cryptography.fernet import Fernet
        except ImportError as exc:
            raise RuntimeError(
                "cryptography is required for enterprise policy features. "
                "Install with: pip install textforensics[enterprise]"
            ) from exc
        self._Fernet = Fernet

        self._state_path = (
            state_path
            if state_path is not None
            else Path(
                os.environ.get(
                    "TEXTFORENSICS_POLICY_STATE",
                    str(Path.home() / ".textforensics" / "policy-state.enc"),
                )
            )
        )
        self._key_path = (
            key_path
            if key_path is not None
            else Path(
                os.environ.get(
                    "TEXTFORENSICS_POLICY_KEY",
                    str(Path.home() / ".textforensics" / "policy-key.key"),
                )
            )
        )
        self._Fernet = Fernet

        # Key initialization and the first state load are one locked
        # transaction (S02): two processes creating the floor at once
        # must agree on one key, and neither may snapshot state the
        # other is about to advance.
        with _policy_floor_lock(self._state_path):
            if key is not None:
                self._key = key
            else:
                self._key = self._load_or_generate_key()
            self._fernet = self._Fernet(self._key)
            self._state = self._load_state()

    # -- key management ----------------------------------------------------

    @staticmethod
    def _atomic_write_bytes(path: Path, data: bytes) -> None:
        """Write bytes atomically: temp file in the same directory + replace.

        A torn write must never leave a half-written key or state file
        behind; ``os.replace`` makes the switch atomic on one filesystem.
        """
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f"{path.name}.", dir=path.parent)
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as tmp:
                tmp.write(data)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(tmp_path, path)
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise

    def _load_or_generate_key(self) -> bytes:
        """Load the Fernet key or generate and persist a new one.

        An existing key file is NEVER overwritten. A legacy 32-byte raw key
        is converted to its base64 form (same key material, only the
        encoding changes) and re-persisted in that form as an explicit
        one-time migration. Any other content raises :class:`PolicyKeyError`
        naming the key path. A new key is generated only when no key file
        exists. A candidate key is accepted only if ``Fernet()`` accepts
        it — validated by construction, not by length-sniffing alone.
        """
        if self._key_path.exists():
            raw = self._key_path.read_bytes()
            # Check the 32-byte legacy length BEFORE stripping: a raw key
            # may end (or start) in a whitespace byte that .strip() would
            # remove, shrinking it to 31 bytes and making a valid legacy
            # key look invalid (flaky PolicyKeyError, ~5% of random keys).
            if len(raw) == 32:
                # Legacy raw 32-byte key: convert to base64 form (same key
                # material, encoding only) and re-persist the converted form.
                converted = base64.urlsafe_b64encode(raw)
                self._Fernet(converted)  # validate by construction
                self._atomic_write_bytes(self._key_path, converted)
                return converted
            stripped = raw.strip()
            try:
                self._Fernet(stripped)
            except Exception as exc:
                raise PolicyKeyError(
                    f"invalid policy key file: {self._key_path}. The file is "
                    "not a valid Fernet key. Delete it (or replace it with "
                    "a valid key) to generate a fresh key explicitly; a new "
                    "key is never generated over an existing key file."
                ) from exc
            return stripped
        # Generate a new key (only when no key file exists).
        new_key = self._Fernet.generate_key()
        self._atomic_write_bytes(self._key_path, new_key)
        return new_key

    def get_key(self) -> bytes:
        return self._key

    def get_key_path(self) -> Path:
        return self._key_path

    # -- state persistence -------------------------------------------------

    def _load_state(self) -> PolicyState:
        """Load encrypted state from disk or return defaults.

        Only a MISSING state file yields defaults. A state file that exists
        but cannot be decrypted or parsed raises
        :class:`PolicyStateCorruptError` — the floor must never silently
        reset to revision 0, which would let any policy re-base it.
        """
        state_file = Path(self._state_path)
        if not state_file.exists():
            return PolicyState()
        try:
            token = state_file.read_bytes()
            decrypted = self._fernet.decrypt(token)
            data = json.loads(decrypted)
            return PolicyState.from_dict(data)
        except Exception as exc:
            # Log the path only — never the key or ciphertext.
            logger.error(
                "policy state file %s exists but cannot be decrypted or "
                "parsed; refusing to reset the revision floor",
                state_file,
            )
            raise PolicyStateCorruptError(
                f"policy state file {state_file} exists but cannot be "
                "decrypted or parsed (tampered, wrong key, truncated, or "
                "malformed). The revision floor is not reset; restore the "
                "state file or delete it explicitly to start from a fresh "
                "floor."
            ) from exc

    def _persist(self, state: PolicyState) -> None:
        """Encrypt and atomically persist ``state`` to disk.

        Writes durable state only; it never touches the in-memory
        ``self._state``. Callers persist first and publish to memory
        only after the write succeeds, so a failed persistence can
        never leave the object claiming a floor the disk does not
        have (S02).
        """
        state_file = Path(self._state_path)
        state_file.parent.mkdir(parents=True, exist_ok=True)
        encrypted = self._fernet.encrypt(
            json.dumps(state.to_dict(), separators=(",", ":")).encode("utf-8")
        )
        self._atomic_write_bytes(state_file, encrypted)

    def save_state(self) -> None:
        """Encrypt and persist current state to disk (atomically)."""
        with _policy_floor_lock(self._state_path):
            self._persist(self._state)

    @property
    def state(self) -> PolicyState:
        return self._state

    @property
    def floor_revision(self) -> int:
        return self._state.floor_revision

    @property
    def floor_digest(self) -> str:
        return self._state.floor_digest

    # -- core rejection-rejector logic -------------------------------------

    @staticmethod
    def _check_against(policy: EnterprisePolicy, state: PolicyState) -> list[str]:
        """Rejection reasons for ``policy`` against ``state`` (pure).

        No disk or in-memory access: the caller supplies the state the
        check was computed against, so a check and the advance that
        follows it can share one freshly reloaded snapshot.
        """
        rejections: list[str] = []

        if policy.revision < state.floor_revision:
            rejections.append(
                f"ROLLBACK: revision {policy.revision} < floor "
                f"{state.floor_revision}. Policy rollback is not allowed."
            )
        elif policy.revision == state.floor_revision:
            expected_digest = state.floor_digest
            if expected_digest and policy.digest != expected_digest:
                rejections.append(
                    f"DRIFT: same-revision drift detected at revision "
                    f"{policy.revision}. Expected digest {expected_digest[:16]}..., "
                    f"got {policy.digest[:16]}..."
                )

        return rejections

    @staticmethod
    def _advanced_state(policy: EnterprisePolicy, state: PolicyState) -> PolicyState | None:
        """Return the state after ``policy`` advances ``state``, or ``None``.

        Advances only when the policy revision is strictly greater than
        the floor, or when the floor has never been set. Returns a new
        :class:`PolicyState` (the input is never mutated), so the caller
        can persist it before publishing it to memory.
        """
        if policy.revision > state.floor_revision:
            return PolicyState(
                floor_revision=policy.revision,
                floor_digest=policy.digest,
                history=[
                    *state.history,
                    {
                        "revision": policy.revision,
                        "digest": policy.digest,
                        "action": "advance",
                    },
                ],
            )
        if state.floor_revision == 0 and not state.floor_digest:
            # First policy loaded: set the floor
            return PolicyState(
                floor_revision=policy.revision,
                floor_digest=policy.digest,
                history=[
                    *state.history,
                    {
                        "revision": policy.revision,
                        "digest": policy.digest,
                        "action": "initialize",
                    },
                ],
            )
        return None

    def check_policy(self, policy: EnterprisePolicy) -> list[str]:
        """Check a policy against the revision floor.

        Returns a list of rejection reasons (empty if accepted). The
        persisted state is re-read under the floor lock first: a stale
        instance checks against the disk floor, never its snapshot
        (S02). The in-memory view is refreshed to the reloaded state.
        """
        with _policy_floor_lock(self._state_path):
            self._state = self._load_state()
            return self._check_against(policy, self._state)

    def advance_floor(self, policy: EnterprisePolicy) -> None:
        """Advance the floor to the policy's revision and digest.

        Only advances if the policy revision is strictly greater than the
        current floor, or if the floor has never been set. The persisted
        state is re-read under the floor lock first, and the new state is
        persisted before the in-memory floor is updated, so a stale
        instance can never lower the disk floor and a failed write can
        never publish an un-persisted advance (S02).
        """
        with _policy_floor_lock(self._state_path):
            fresh = self._load_state()
            new_state = self._advanced_state(policy, fresh)
            if new_state is not None:
                self._persist(new_state)
            self._state = new_state if new_state is not None else fresh

    def check_and_advance(self, policy: EnterprisePolicy) -> list[str]:
        """Check a policy and advance the floor in one transaction.

        The reload, the check, the advance and the persist all run
        under one hold of the floor lock, so no other instance can
        advance the floor between this instance's check and its commit
        (S02). Returns a list of rejection reasons (empty if accepted
        and advanced). Callers that check and then advance in two
        separate calls must use this method instead.
        """
        with _policy_floor_lock(self._state_path):
            fresh = self._load_state()
            rejections = self._check_against(policy, fresh)
            if rejections:
                self._state = fresh
                return rejections
            new_state = self._advanced_state(policy, fresh)
            if new_state is not None:
                self._persist(new_state)
            self._state = new_state if new_state is not None else fresh
            return []

    def reset(self) -> None:
        """Reset the floor to initial state. Use with caution."""
        with _policy_floor_lock(self._state_path):
            fresh = PolicyState()
            self._persist(fresh)
            self._state = fresh


def _validate_admitted_policy(policy: EnterprisePolicy) -> list[str]:
    """Validate a policy for admission to an :class:`EnterprisePolicyEngine`.

    This is the ONE validated admission path (S22/§4.2.2 item 3): the
    constructor, the ``policy`` setter and :meth:`load_policy` all go
    through it, so no unvalidated policy can reach :meth:`evaluate`.

    * rule shapes/actions were already enforced at construction
      (:meth:`EnterprisePolicy.__post_init__`); this re-checks them so
      a policy object that bypassed construction is still refused;
    * a non-empty ``conditions`` mapping is rejected explicitly:
      conditions are schema-accepted but have no implemented grammar
      yet, and silently ignoring them would let an operator believe a
      condition applies when it does not (S22/§4.2.2 item 2).

    Digest integrity is NOT checked here: it is verified by
    :meth:`load_policy`, the path that reads a stored digest from disk
    and compares it against the recomputed digest. An in-memory policy
    carries no stored integrity claim to verify (floor tests
    deliberately construct policies with placeholder digests), so the
    engine validates semantics here and leaves digest verification to
    disk admission.
    """
    errors = _validate_policy_rules(policy.rules)
    for rule in policy.rules:
        conditions = rule.get("conditions") if isinstance(rule, Mapping) else None
        if isinstance(conditions, Mapping) and conditions:
            errors.append(
                f"Rule {rule.get('id')!r} carries conditions {dict(conditions)!r}, "
                "but no condition grammar is implemented yet: conditions are "
                "rejected until one is specified. Remove the conditions or "
                "wait for a specified condition grammar."
            )
    return errors


class EnterprisePolicyEngine:
    """Enforces enterprise policy rules against operations.

    The engine loads a validated ``EnterprisePolicy``, checks the revision
    floor, and then evaluates the policy's rules. Each rule has an ``action``
    (enforce, warn, log, disable) and a ``scope``.

    Example usage::

        engine = EnterprisePolicyEngine(policy_file="enterprise.json")
        result = engine.evaluate("analysis")
        if result.violations:
            print("Policy violations detected!")
    """

    def __init__(
        self,
        policy: EnterprisePolicy | None = None,
        floor: PolicyRevisionFloor | None = None,
    ) -> None:
        if policy is not None:
            errors = _validate_admitted_policy(policy)
            if errors:
                raise ValueError("; ".join(errors))
        self._policy = policy
        self._floor = floor

    @property
    def policy(self) -> EnterprisePolicy | None:
        return self._policy

    @policy.setter
    def policy(self, value: EnterprisePolicy) -> None:
        # One validated admission path: the setter refuses unvalidated
        # policies instead of silently storing them (S22/§4.2.2 item 3).
        errors = _validate_admitted_policy(value)
        if errors:
            raise ValueError("; ".join(errors))
        self._policy = value

    @property
    def floor(self) -> PolicyRevisionFloor | None:
        return self._floor

    def load_policy(
        self,
        policy_data: dict[str, Any],
        *,
        floor: PolicyRevisionFloor | None = None,
    ) -> list[str]:
        """Load and validate a policy from a dictionary.

        Steps:
        1. JSON Schema validation
        2. Compute digest
        3. Revision floor check
        4. Advance floor if valid

        Returns a list of rejection reasons.
        """
        # 1. Schema validation
        errors = validate_enterprise_policy(policy_data)
        if errors:
            return errors

        # 2. Compute digest (single implementation: compute_policy_digest)
        try:
            computed_digest = compute_policy_digest(
                EnterprisePolicy(
                    revision=int(policy_data["revision"]),
                    digest="",
                    settings=dict(policy_data.get("settings", {})),
                    rules=[dict(r) for r in policy_data.get("rules", [])],
                )
            )
        except ValueError as exc:
            return [str(exc)]

        # If the policy has a digest field, compare
        if "digest" in policy_data and policy_data["digest"] != computed_digest:
            return [
                f"Digest mismatch: stored {policy_data['digest'][:16]}... "
                f"computed {computed_digest[:16]}..."
            ]

        try:
            policy = EnterprisePolicy(
                revision=int(policy_data["revision"]),
                digest=computed_digest,
                settings=dict(policy_data.get("settings", {})),
                rules=[dict(r) for r in policy_data.get("rules", [])],
            )
        except ValueError as exc:
            return [str(exc)]

        # 2b. Admission validation (the one validated admission path):
        # non-empty conditions are rejected explicitly — they have no
        # implemented grammar yet and must not be silently ignored.
        admission_errors = _validate_admitted_policy(policy)
        if admission_errors:
            return admission_errors

        # 3. Floor check + advance in ONE transaction (S02): a stale
        # instance re-reads the persisted floor under the lock, and no
        # other instance can advance between the check and the commit.
        rev_floor = floor or self._floor
        if rev_floor:
            rejections = rev_floor.check_and_advance(policy)
            if rejections:
                return rejections

        self._policy = policy
        return []

    def evaluate(self, scope: str) -> dict[str, Any]:
        """Evaluate active policy rules for a given scope.

        A rule matches when its ``scope`` is ``"all"`` or equals ``scope``.
        Matching rules are collected by action:

        - ``"enforce"`` rules become ``violations``,
        - ``"warn"`` rules become ``warnings``,
        - ``"log"`` rules become ``logs``,
        - ``"disable"`` rules become ``disabled`` (the scope is disabled
          for the operation being evaluated).

        Status precedence is: violations beat warnings, warnings beat
        disabled, and disabled beats ok. A matching ``"disable"`` rule
        therefore reports status ``"disabled"`` only when no violation
        or warning applies; it is still listed in ``disabled`` when a
        violation or warning wins.

        Returns:
            A dict with:
            - ``scope``: the scope evaluated
            - ``revision``: current policy revision
            - ``rules_checked``: number of rules evaluated
            - ``violations``: list of violated rules
            - ``warnings``: list of warning rules
            - ``logs``: list of logged rules
            - ``disabled``: list of disable rules that matched, each
              with ``rule_id``, ``description`` and ``scope``
            - ``disabled_scopes``: distinct scopes of the matching
              disable rules, in order of first appearance
            - ``status``: "ok", "warning", "violation", "disabled",
              or "no_policy"
        """
        if self._policy is None:
            return {
                "scope": scope,
                "revision": None,
                "rules_checked": 0,
                "violations": [],
                "warnings": [],
                "logs": [],
                "disabled": [],
                "disabled_scopes": [],
                "status": "no_policy",
            }

        violations: list[dict[str, Any]] = []
        warnings: list[dict[str, Any]] = []
        logs: list[dict[str, Any]] = []
        disabled: list[dict[str, Any]] = []
        disabled_scopes: list[str] = []
        rules_checked = 0

        for rule in self._policy.rules:
            rule_scope = rule.get("scope", "")
            if rule_scope != "all" and rule_scope != scope:
                continue

            rules_checked += 1
            action = rule.get("action", "log")

            if action == "enforce":
                violations.append({"rule_id": rule["id"], "description": rule["description"]})
            elif action == "warn":
                warnings.append({"rule_id": rule["id"], "description": rule["description"]})
            elif action == "log":
                logs.append({"rule_id": rule["id"], "description": rule["description"]})
            elif action == "disable":
                disabled.append(
                    {
                        "rule_id": rule["id"],
                        "description": rule["description"],
                        "scope": rule_scope,
                    }
                )
                if rule_scope not in disabled_scopes:
                    disabled_scopes.append(rule_scope)
            else:
                # Defence in depth: an unknown action must never fall
                # through to status "ok" (S22/§4.2.2 item 3). Construction
                # rejects unknown actions, but a policy object that
                # bypassed construction is still a violation here.
                violations.append(
                    {
                        "rule_id": rule["id"],
                        "description": (
                            f"Unknown action {action!r} on rule {rule['id']!r}: "
                            "the rule cannot be honoured, so the scope is in violation."
                        ),
                    }
                )

        if violations:
            status = "violation"
        elif warnings:
            status = "warning"
        elif disabled:
            status = "disabled"
        else:
            status = "ok"

        return {
            "scope": scope,
            "revision": self._policy.revision,
            "rules_checked": rules_checked,
            "violations": violations,
            "warnings": warnings,
            "logs": logs,
            "disabled": disabled,
            "disabled_scopes": disabled_scopes,
            "status": status,
        }

    def get_status(self) -> dict[str, Any]:
        """Return the current engine status including floor information."""
        result: dict[str, Any] = {"policy_loaded": self._policy is not None}
        if self._policy:
            result["revision"] = self._policy.revision
            result["digest"] = self._policy.digest
        if self._floor:
            result["floor_revision"] = self._floor.floor_revision
            result["floor_digest"] = self._floor.floor_digest
            result["history"] = self._floor.state.history
        return result

    def export(self) -> dict[str, Any]:
        """Export the current policy state including floor information."""
        result: dict[str, Any] = {}
        if self._policy:
            result["policy"] = self._policy.to_dict()
        if self._floor:
            result["floor"] = {
                "floor_revision": self._floor.floor_revision,
                "floor_digest": self._floor.floor_digest,
                "history": self._floor.state.history,
            }
        return result
