"""Stateless session multiplicity budget with BH-FDR adjustment and SQL audit trail (L-INSIGHTS).

Pure function module (no FastAPI imports). Implements API.md Wave 6 pin 2d:
- De-duplicates identical re-runs by `(source, normalized_sql, params, label, metric)`, updating
  `ran_at`. The label and metric are part of the key because distinct tests can share one SQL trace
  (e.g. four KPI cards, or several Explore findings read from the same query).
- Accounts for multi-test scans via `family_size`, `scan_id`, and optional `scan_p_values` so an
  Explore scan of `m` hypotheses expands the BH-FDR family size to `m` without double-counting
  multiple logged findings that share a `scan_id`.
- Keeps an Explore scan's verdict final (B4 invariant): for scan members the session q-value is
  `max(q_session, q_scan)`, where `q_scan` is the BH q-value inside the scan's own family, so a
  finding the scan did not reject cannot become "significant" merely because unrelated small-p
  tests were added to the session.
- Computes exact Benjamini-Hochberg q-values via `services.hypothesis.bh_fdr` (backed by
  `scipy.stats.false_discovery_control(..., method="bh")`).
- Flags findings that were raw-significant (`p < alpha`) but no longer clear BH-FDR
  (`q >= alpha`) as `flipped_by_fdr = True`.
- Concatenates every logged test's `sql` trace into a single `[<test id>] <label>` audit trail.
"""

from __future__ import annotations

import json
import math
from typing import Any

from app.schemas import (
    SessionBudgetEntry,
    SessionBudgetRequest,
    SessionBudgetResponse,
    SessionTestRecord,
    SqlTraceEntry,
)
from app.services.hypothesis import bh_fdr


def _normalize_sql(sql: str) -> str:
    """Collapse arbitrary whitespace to single spaces for re-run de-duplication."""
    return " ".join(sql.split())


def _canonical_params(params: list[Any]) -> str:
    return json.dumps(params, sort_keys=True, separators=(",", ":"), default=str)


def _dedupe_key(record: SessionTestRecord) -> tuple[Any, ...]:
    """Key matching identical re-runs: `(source, normalized_sql, params, label, metric)`.

    The label and metric keep distinct tests that happen to share one SQL trace apart; only a true
    re-run (same SQL, same params, same test) collapses. When a test carries no SQL trace entries,
    the key is `(source, label, metric)`.
    """
    if not record.sql:
        return (record.source, "__no_sql__", record.label, record.metric)
    sql_sig = tuple(
        (_normalize_sql(entry.sql), _canonical_params(entry.params)) for entry in record.sql
    )
    return (record.source, sql_sig, record.label, record.metric)


def _deduplicate(records: list[SessionTestRecord]) -> list[SessionTestRecord]:
    """Keep first-seen order; re-runs update `ran_at` (and latest test metadata) in place."""
    seen: dict[tuple[Any, ...], int] = {}
    deduped: list[SessionTestRecord] = []
    for record in records:
        key = _dedupe_key(record)
        if key in seen:
            idx = seen[key]
            existing = deduped[idx]
            deduped[idx] = existing.model_copy(
                update={
                    "ran_at": record.ran_at,
                    "p_value": record.p_value if record.p_value is not None else existing.p_value,
                    "verdict_state": (
                        record.verdict_state
                        if record.verdict_state is not None
                        else existing.verdict_state
                    ),
                    "family_size": record.family_size or existing.family_size,
                    "scan_id": record.scan_id or existing.scan_id,
                    "scan_p_values": (
                        record.scan_p_values
                        if record.scan_p_values is not None
                        else existing.scan_p_values
                    ),
                }
            )
        else:
            seen[key] = len(deduped)
            deduped.append(record)
    return deduped


def _remove_matched_p(pool: list[float], target: float, tol: float = 1e-12) -> bool:
    """Remove one matching p-value from `pool` (closest within `tol`); return True if removed."""
    best_idx: int | None = None
    best_diff = tol
    for idx, val in enumerate(pool):
        diff = abs(val - target)
        if diff <= best_diff:
            best_diff = diff
            best_idx = idx
    if best_idx is not None:
        pool.pop(best_idx)
        return True
    return False


def compute_session_budget(request: SessionBudgetRequest) -> SessionBudgetResponse:
    """Compute BH-FDR adjusted session multiplicity budget and concatenated SQL audit trail."""
    alpha = float(request.alpha)
    records = _deduplicate(list(request.tests))

    # Build the BH-FDR p-value vector:
    # - First, one slot per deduped record that has a finite p-value.
    # - Second, expand multi-test scans (`family_size > 1` or `scan_p_values`) without
    #   double-counting records that share a `scan_id`.
    entry_p_indices: dict[int, int] = {}
    bh_p_values: list[float] = []
    for idx, rec in enumerate(records):
        if rec.p_value is not None and math.isfinite(rec.p_value):
            entry_p_indices[idx] = len(bh_p_values)
            bh_p_values.append(float(rec.p_value))

    # Group records by scan_id (records with scan_id=None form singleton groups).
    scan_groups: dict[str, list[int]] = {}
    singleton_indices: list[int] = []
    for idx, rec in enumerate(records):
        if rec.scan_id:
            scan_groups.setdefault(rec.scan_id, []).append(idx)
        else:
            singleton_indices.append(idx)

    effective_n_tests = 0
    # Per-record q-value inside the record's own scan family (B4: a scan's verdict is a floor).
    scan_q_floor: dict[int, float] = {}

    def _account_group(indices: list[int]) -> None:
        nonlocal effective_n_tests
        group_recs = [records[i] for i in indices]
        declared_family = max((r.family_size or 1) for r in group_recs)
        scan_vec: list[float] | None = None
        for r in group_recs:
            if r.scan_p_values:
                scan_vec = [float(p) for p in r.scan_p_values if math.isfinite(p)]
                break

        logged_with_p = [
            float(records[i].p_value)
            for i in indices
            if i in entry_p_indices and records[i].p_value is not None
        ]
        target_family = max(declared_family, len(indices), len(scan_vec) if scan_vec else 0)
        effective_n_tests += target_family

        if scan_vec is not None or declared_family > 1:
            family = list(scan_vec) if scan_vec is not None else list(logged_with_p)
            family.extend([1.0] * max(0, target_family - len(family)))
            family_q = bh_fdr(family, q=alpha).q_values
            for i in indices:
                p_i = records[i].p_value
                if i not in entry_p_indices or p_i is None:
                    continue
                p_val = float(p_i)
                best = min(range(len(family)), key=lambda k: abs(family[k] - p_val))
                if abs(family[best] - p_val) <= 1e-9:
                    q_scan = family_q[best]
                else:
                    # The member's p is missing from the scan vector (e.g. a rounded copy):
                    # fail safe by adding it to the family in place of a padding slot.
                    fam2 = list(family)
                    if 1.0 in fam2 and p_val < 1.0:
                        fam2[fam2.index(1.0)] = p_val
                    else:
                        fam2.append(p_val)
                    q_scan = bh_fdr(fam2, q=alpha).q_values[fam2.index(p_val)]
                if q_scan is not None:
                    scan_q_floor[i] = float(q_scan)

        extra_needed = max(0, target_family - len(logged_with_p))
        if extra_needed <= 0:
            return

        if scan_vec is not None:
            remaining = list(scan_vec)
            for p_val in logged_with_p:
                _remove_matched_p(remaining, p_val)
            # Take at most `extra_needed` background p-values; pad conservatively with 1.0 if short.
            extras = remaining[:extra_needed]
            if len(extras) < extra_needed:
                extras.extend([1.0] * (extra_needed - len(extras)))
            bh_p_values.extend(extras)
        else:
            # Conservative fallback when scan_p_values is omitted (API.md Wave 6 pin 2d).
            bh_p_values.extend([1.0] * extra_needed)

    for grp_indices in scan_groups.values():
        _account_group(grp_indices)
    for idx in singleton_indices:
        _account_group([idx])

    q_vector: list[float | None] = []
    if bh_p_values:
        fdr = bh_fdr(bh_p_values, q=alpha)
        q_vector = fdr.q_values

    entries: list[SessionBudgetEntry] = []
    audit_sql: list[SqlTraceEntry] = []
    n_raw_sig = 0
    n_fdr_sig = 0

    for idx, rec in enumerate(records):
        p_val = float(rec.p_value) if rec.p_value is not None else None
        q_val: float | None = None
        if idx in entry_p_indices:
            raw_q = q_vector[entry_p_indices[idx]]
            q_val = float(raw_q) if raw_q is not None else None
            if q_val is not None and idx in scan_q_floor:
                q_val = max(q_val, scan_q_floor[idx])

        raw_sig = p_val is not None and p_val < alpha
        fdr_sig = q_val is not None and q_val < alpha
        flipped = raw_sig and not fdr_sig
        if raw_sig:
            n_raw_sig += 1
        if fdr_sig:
            n_fdr_sig += 1

        entries.append(
            SessionBudgetEntry(
                id=rec.id,
                ran_at=rec.ran_at,
                source=rec.source,
                label=rec.label,
                metric=rec.metric,
                p_value=p_val,
                q_value=q_val,
                raw_significant=raw_sig,
                fdr_significant=fdr_sig,
                flipped_by_fdr=flipped,
                verdict_state=rec.verdict_state,
                sql=list(rec.sql),
            )
        )
        for trace in rec.sql:
            audit_sql.append(
                SqlTraceEntry(
                    label=f"[{rec.id}] {trace.label}",
                    sql=trace.sql,
                    params=list(trace.params),
                )
            )

    noun = "test" if effective_n_tests == 1 else "tests"
    badge_text = f"{effective_n_tests} {noun} this session · FDR-adjusted"
    warning: str | None = None
    if n_raw_sig > n_fdr_sig:
        n_flipped = n_raw_sig - n_fdr_sig
        warning = (
            f"{n_flipped} of {n_raw_sig} raw-significant test(s) no longer clear "
            f"BH-FDR at α = {alpha:g}."
        )

    return SessionBudgetResponse(
        n_tests=effective_n_tests,
        n_with_p=len(bh_p_values),
        alpha=alpha,
        fdr_method="bh",
        n_raw_significant=n_raw_sig,
        n_fdr_significant=n_fdr_sig,
        badge_text=badge_text,
        warning=warning,
        entries=entries,
        sql=audit_sql,
    )
