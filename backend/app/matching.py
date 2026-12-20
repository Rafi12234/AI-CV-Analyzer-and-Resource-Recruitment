"""Single best position recommendation; retain comparisons for human review."""
from fractions import Fraction


def evidence_counts(criteria):
    """Count verified evidence, never rely on an AI-generated score."""
    result = dict(criterion_count=0, essential_count=0, essential_documented=0,
                  optional_count=0, optional_documented=0, evidence_count=0)
    for criterion in criteria:
        result["criterion_count"] += 1
        documented = criterion.get("status", criterion.get("effective_evidence_status")) == "documented"
        if criterion.get("is_essential"):
            result["essential_count"] += 1
            result["essential_documented"] += int(documented)
        else:
            result["optional_count"] += 1
            result["optional_documented"] += int(documented)
        result["evidence_count"] += int(documented)
    return result


def eligibility(assessment):
    """Require every essential criterion; if none are marked, require all."""
    n = int(assessment.get("criterion_count") or 0)
    essential = int(assessment.get("essential_count") or 0)
    if not n:
        return False
    if essential:
        return int(assessment.get("essential_documented") or 0) == essential
    return int(assessment.get("optional_documented") or 0) == n


def preference_score(assessment):
    """Only compare optional job evidence after eligibility is established."""
    total = int(assessment.get("optional_count") or 0)
    documented = int(assessment.get("optional_documented") or 0)
    # When the owner marked no essentials, all criteria are treated as required.
    if not assessment.get("essential_count"):
        return (Fraction(0), 0)
    return (Fraction(documented, total) if total else Fraction(0), documented)


def choose_position(assessments):
    """Return at most one mapping_id, plus an explainable disposition.

    A reviewed selection takes priority. An unresolved equal match or
    insufficient evidence is not silently assigned to a position.
    """
    reviewed = [a for a in assessments if a.get("review_status") in {"confirmed", "corrected"}]
    if len(reviewed) == 1:
        return reviewed[0]["mapping_id"], "Owner-confirmed position."
    if len(reviewed) > 1:
        return None, "Multiple prior owner selections; resolve them before assigning a position."
    possible = [a for a in assessments if eligibility(a)]
    if not possible:
        if any(a.get("evidence_count") for a in assessments):
            return None, "Some relevant evidence exists, but all required criteria are not documented."
        return None, "No position has sufficient documented matching evidence."
    best = max(preference_score(a) for a in possible)
    winners = [a for a in possible if preference_score(a) == best]
    if len(winners) != 1:
        return None, "Multiple positions have equally supported requirements; review before assigning."
    if winners[0].get("review_status") == "not_selected":
        return None, "Owner removed the automatic match; review before assigning another position."
    return winners[0]["mapping_id"], "Required criteria documented; strongest supported position."
