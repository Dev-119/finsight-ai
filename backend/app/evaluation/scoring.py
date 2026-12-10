def evaluate_evidence_quality(
    *,
    claims_received: int,
    citation_valid_claims: int,
    claims_supported: int,
    metric_sets_checked: int,
    metric_sets_passed: int,
) -> dict[str, int | float | None]:
    """Return compact, deterministic quality measures for a research report."""
    return {
        "claims_received": claims_received,
        "citation_valid_claims": citation_valid_claims,
        "claims_supported": claims_supported,
        "claims_rejected": claims_received - claims_supported,
        "claim_support_rate": (
            round(claims_supported / claims_received, 4) if claims_received else None
        ),
        "metric_sets_checked": metric_sets_checked,
        "metric_sets_passed": metric_sets_passed,
        "metric_validation_rate": (
            round(metric_sets_passed / metric_sets_checked, 4) if metric_sets_checked else None
        ),
    }
