"""DecisionService: checked, all-or-nothing, journaled actions on the decision graph."""
from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable

from decigraph.graph.builder import GraphBuilder
from decigraph.graph.models import Edge
from decigraph.graph.repository import JSONEdgeRepository, serialize_edge
from decigraph.graph.validation import GraphValidator, ValidationIssue
from decigraph.repositories.errors import DecisionAlreadyExists, RepositoryError
from decigraph.repositories.filesystem import MarkdownDecisionRepository
from decigraph.repositories.markdown import render_markdown
from decigraph.schema import DECISION_ID_PATTERN, SCHEMA_VERSION, Decision, utc_now
from decigraph.service.actors import Actor
from decigraph.service.errors import GraphRuleViolation, NotFound, RepositoryUnreadable
from decigraph.service.journal import JournalEvent, JournalRepository, RecordChange, serialize_event
from decigraph.service.policy import DecisionPolicy
from decigraph.service.results import ActionResult
from decigraph.service.unit_of_work import UnitOfWork

GraphState = tuple[list[Decision], list[Edge]]


def _issue_key(issue: ValidationIssue) -> tuple:
    return (issue.code, issue.decision_ids, issue.edge_id)


class DecisionService:
    """Every caller (MCP server, plugin, CI) goes through this class, never the repositories."""

    def __init__(self, repository_root: str | Path, *, directory_name: str = ".decisions",
                 clock: Callable[[], datetime] = utc_now) -> None:
        self.repository_root = Path(repository_root).expanduser().resolve()
        self.base_dir = self.repository_root / directory_name
        self.decisions = MarkdownDecisionRepository(self.repository_root, directory_name)
        self.edges = JSONEdgeRepository(self.repository_root, directory_name)
        self.journal = JournalRepository(self.base_dir)
        self._builder = GraphBuilder(self.repository_root, self.decisions, self.edges, directory_name=directory_name)
        self._validator = GraphValidator()
        self._clock = clock
        self._lock = threading.RLock()

    # ------------------------------------------------------------------ lifecycle

    def propose(self, decision: Decision, *, actor: Actor) -> ActionResult:
        """Save a new decision as ``proposed``, whatever status the input carries."""
        with self._lock:
            before = self._begin("propose", actor)
            if any(existing.id == decision.id for existing in before[0]):
                raise DecisionAlreadyExists(f"Decision {decision.id} already exists")
            now = self._clock()
            proposed = Decision.model_validate({
                **decision.model_dump(mode="python"),
                "schema_version": SCHEMA_VERSION, "revision": 1, "status": "proposed",
                "proposed_by": actor.label(), "decided_by": None, "decided_at": None, "approval": None,
                "created_at": now, "updated_at": now,
            })
            return self._apply("propose", actor, before=before, put_decisions=[proposed])

    # ---------------------------------------------------------------------- reads

    def get(self, decision_id: str) -> Decision:
        decisions, _ = self._load()
        return self._require(decisions, decision_id)

    # -------------------------------------------------------------------- helpers

    def _begin(self, action: str, actor: Actor) -> GraphState:
        """Start of every write action: permission check, then a full, strict load."""
        DecisionPolicy.load(self.base_dir).check(action, actor)
        return self._load()

    def _load(self) -> GraphState:
        """Read every record.

        Rules cannot be checked against a partly-loaded graph, so any unparseable
        file raises RepositoryUnreadable naming all of them.
        """
        decisions: list[Decision] = []
        edges: list[Edge] = []
        unreadable: list[Path] = []
        for repository, pattern, records in (
            (self.decisions, "dec_*.md", decisions),
            (self.edges, "edge_*.json", edges),
        ):
            for path in sorted(repository.storage_dir.glob(pattern)):
                try:
                    record = repository.get(path.stem)
                except (RepositoryError, ValueError):
                    unreadable.append(path)
                    continue
                if record is not None:
                    records.append(record)
        if unreadable:
            raise RepositoryUnreadable(unreadable)
        return decisions, edges

    @staticmethod
    def _require(decisions: Iterable[Decision], decision_id: str) -> Decision:
        if isinstance(decision_id, str) and DECISION_ID_PATTERN.fullmatch(decision_id):
            for decision in decisions:
                if decision.id == decision_id:
                    return decision
        raise NotFound(f"Decision {decision_id!r} does not exist")

    def _apply(self, action: str, actor: Actor, *, before: GraphState,
               put_decisions: Iterable[Decision] = (), put_edges: Iterable[Edge] = (),
               remove_edges: Iterable[Edge] = (), note: str = "") -> ActionResult:
        """The one write path: check the proposed state, then commit records + journal together."""
        put_decisions, put_edges, remove_edges = list(put_decisions), list(put_edges), list(remove_edges)
        old_decisions = {decision.id: decision for decision in before[0]}
        old_edges = {edge.edge_id: edge for edge in before[1]}

        new_decisions = {**old_decisions, **{decision.id: decision for decision in put_decisions}}
        new_edges = {**old_edges, **{edge.edge_id: edge for edge in put_edges}}
        for edge in remove_edges:
            new_edges.pop(edge.edge_id, None)

        # Refuse anything that adds a *new* error. Problems that were already there
        # (e.g. from a messy merge) must not block unrelated work.
        before_report = self._validator.validate(*before)
        after_report = self._validator.validate(list(new_decisions.values()), list(new_edges.values()))
        known_errors = {_issue_key(issue) for issue in before_report.errors}
        new_errors = [issue for issue in after_report.errors if _issue_key(issue) not in known_errors]
        if new_errors:
            raise GraphRuleViolation(
                f"{action} refused: " + "; ".join(issue.message for issue in new_errors), new_errors)
        known_warnings = {_issue_key(issue) for issue in before_report.warnings}
        warnings = [issue for issue in after_report.warnings if _issue_key(issue) not in known_warnings]

        changes: list[RecordChange] = []
        for decision in put_decisions:
            previous = old_decisions.get(decision.id)
            changes.append(RecordChange(
                record_id=decision.id, kind="decision", change="updated" if previous else "created",
                before_revision=previous.revision if previous else None, after_revision=decision.revision,
                before_status=previous.status if previous else None, after_status=decision.status,
            ))
        for edge in put_edges:
            changes.append(RecordChange(record_id=edge.edge_id, kind="edge",
                                        change="updated" if edge.edge_id in old_edges else "created"))
        for edge in remove_edges:
            changes.append(RecordChange(record_id=edge.edge_id, kind="edge", change="deleted"))

        touched_edges = [*put_edges, *remove_edges]
        decision_ids = list(dict.fromkeys(
            [decision.id for decision in put_decisions]
            + [endpoint for edge in touched_edges for endpoint in (edge.source_id, edge.target_id)]))
        event = JournalEvent(
            timestamp=self._clock(), actor=actor, action=action, decision_ids=decision_ids,
            edge_ids=[edge.edge_id for edge in touched_edges], changes=changes, note=note,
        )

        unit = UnitOfWork()
        for decision in put_decisions:
            unit.write(self.decisions.path_for(decision.id), render_markdown(decision))
        for edge in put_edges:
            unit.write(self.edges.path_for(edge.edge_id), serialize_edge(edge))
        for edge in remove_edges:
            unit.delete(self.edges.path_for(edge.edge_id))
        unit.write(self.journal.path_for(event), serialize_event(event))
        unit.commit()

        self._builder.build()
        return ActionResult(
            action=action, decisions=put_decisions, edges=put_edges,
            removed_edges=[edge.edge_id for edge in remove_edges], event=event, warnings=warnings,
        )
