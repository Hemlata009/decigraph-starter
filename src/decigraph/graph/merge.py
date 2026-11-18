"""Merge-level graph validation and conservative semantic review findings."""
from __future__ import annotations
from dataclasses import dataclass, field
from decigraph.graph.models import Edge
from decigraph.graph.relationships import RelationType
from decigraph.graph.validation import GraphValidator, ValidationIssue, ValidationReport
from decigraph.schema import Decision

@dataclass
class MergeAnalysis:
    validation: ValidationReport
    findings: list[ValidationIssue] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return self.validation.is_valid

class MergeAnalyzer:
    def __init__(self, validator: GraphValidator | None = None) -> None:
        self.validator = validator or GraphValidator()

    def analyze(self, decisions: list[Decision], edges: list[Edge]) -> MergeAnalysis:
        validation = self.validator.validate(decisions, edges)
        by_id = {decision.id: decision for decision in decisions}
        findings: list[ValidationIssue] = []

        # Explicit conflict edges between accepted decisions require human review.
        for edge in edges:
            if edge.relation != RelationType.CONFLICTS_WITH:
                continue
            left, right = by_id.get(edge.source_id), by_id.get(edge.target_id)
            if left and right and (left.status.value if hasattr(left.status, "value") else str(left.status)) == "accepted" and (right.status.value if hasattr(right.status, "value") else str(right.status)) == "accepted":
                findings.append(ValidationIssue(
                    "accepted_decisions_conflict", "warning",
                    f"Accepted decisions '{left.title}' and '{right.title}' are explicitly marked as conflicting",
                    (left.id, right.id), edge.edge_id,
                ))

        # Overlapping scope is a review signal, not proof of contradiction.
        accepted = sorted((d for d in decisions if (d.status.value if hasattr(d.status, "value") else str(d.status)) == "accepted"), key=lambda d: d.id)
        for index, left in enumerate(accepted):
            for right in accepted[index + 1:]:
                shared_components = sorted(set(left.scope.components) & set(right.scope.components))
                shared_paths = sorted(self._overlapping_paths(left.scope.paths, right.scope.paths))
                if shared_components or shared_paths:
                    details = []
                    if shared_components: details.append("components: " + ", ".join(shared_components))
                    if shared_paths: details.append("paths: " + ", ".join(shared_paths))
                    findings.append(ValidationIssue(
                        "accepted_scope_overlap", "warning",
                        f"Accepted decisions '{left.title}' and '{right.title}' overlap in " + "; ".join(details) + ". Review for possible inconsistency; overlap alone is not proof of conflict.",
                        (left.id, right.id),
                    ))
        findings.sort(key=lambda item: (item.code, item.decision_ids))
        return MergeAnalysis(validation=validation, findings=findings)

    @staticmethod
    def _overlapping_paths(left_paths: list[str], right_paths: list[str]) -> set[str]:
        overlaps: set[str] = set()
        for left in left_paths:
            a = left.rstrip("/")
            for right in right_paths:
                b = right.rstrip("/")
                if a == b:
                    overlaps.add(a)
                elif a.startswith(b + "/"):
                    overlaps.add(b)
                elif b.startswith(a + "/"):
                    overlaps.add(a)
        return overlaps
