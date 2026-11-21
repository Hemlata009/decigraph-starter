"""DeciGraph core: versioned decisions and a Git-friendly relationship graph."""
__version__ = "1.0.0"

from decigraph.schema import (
    Alternative, Approval, ApprovalMode, Decision, DecisionQuery, DecisionStatus, ImplementationStatus, Scope, Signoff,
)
from decigraph.graph import Edge, GraphBuilder, GraphValidator, JSONEdgeRepository, MergeAnalyzer, RelationType
from decigraph.repositories.filesystem import MarkdownDecisionRepository
from decigraph.service import Actor, DecisionService

__all__ = [
    "Actor", "DecisionService", "Alternative", "Signoff",
    "Approval", "ApprovalMode", "Decision", "DecisionQuery", "DecisionStatus", "Edge", "GraphBuilder",
    "GraphValidator", "ImplementationStatus", "JSONEdgeRepository",
    "MarkdownDecisionRepository", "MergeAnalyzer", "RelationType", "Scope",
]
