"""DecisionService: checked, all-or-nothing, journaled actions on the decision graph."""
from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable

from decigraph.graph.builder import GraphBuilder
from pydantic import ValidationError

from decigraph.graph.models import Edge
from decigraph.graph.relationships import RelationType, relationship_spec
from decigraph.graph.repository import JSONEdgeRepository, serialize_edge
from decigraph.graph.validation import GraphValidator, ValidationIssue, ValidationReport
from decigraph.repositories.errors import DecisionAlreadyExists, RepositoryError, RevisionConflict
from decigraph.repositories.filesystem import MarkdownDecisionRepository
from decigraph.repositories.markdown import render_markdown
from decigraph.schema import DECISION_ID_PATTERN, SCHEMA_VERSION, Decision, DecisionQuery, utc_now
from decigraph.service.actors import Actor
from decigraph.service.errors import GraphRuleViolation, InvalidAction, NotFound, RepositoryUnreadable
from decigraph.service.journal import JournalEvent, JournalRepository, RecordChange, serialize_event
from decigraph.service.policy import DecisionPolicy
from decigraph.service.results import ActionResult, RelatedDecision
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
            return self._apply("propose", actor, now, before=before, put_decisions=[proposed])

    def accept(self, decision_id: str, *, actor: Actor, expected_revision: int | None = None,
               note: str = "") -> ActionResult:
        """Accept a proposed decision. An agent's acceptance stays flagged until a human confirms it."""
        def changes(current: Decision, now: datetime) -> dict:
            self._require_status("accept", current, {"proposed"})
            return {"status": "accepted", "decided_by": actor.label(), "decided_at": now,
                    "approval": {"mode": actor.kind}}
        return self._change_decision("accept", decision_id, actor, expected_revision, changes, note)

    def reject(self, decision_id: str, *, actor: Actor, reason: str,
               expected_revision: int | None = None) -> ActionResult:
        """Reject a proposed decision. Humans only."""
        def changes(current: Decision, now: datetime) -> dict:
            self._require_reason("reject", reason)
            self._require_status("reject", current, {"proposed"})
            return {"status": "rejected", "decided_by": actor.label(), "decided_at": now,
                    "approval": {"mode": actor.kind}}
        return self._change_decision("reject", decision_id, actor, expected_revision, changes, reason)

    def deprecate(self, decision_id: str, *, actor: Actor, reason: str,
                  expected_revision: int | None = None) -> ActionResult:
        """Retire a decision that is no longer in use. Humans only."""
        def changes(current: Decision, now: datetime) -> dict:
            self._require_reason("deprecate", reason)
            self._require_status("deprecate", current, {"proposed", "accepted", "rejected"})
            return {"status": "deprecated"}
        return self._change_decision("deprecate", decision_id, actor, expected_revision, changes, reason)

    def confirm(self, decision_id: str, *, actor: Actor) -> ActionResult:
        """A human signs off a decision that an agent accepted on its own."""
        def changes(current: Decision, now: datetime) -> dict:
            self._require_status("confirm", current, {"accepted"})
            approval = current.approval
            if approval is None or approval.mode != "agent":
                raise InvalidAction(f"Decision {current.id} was not accepted by an agent; nothing to confirm")
            if approval.confirmed_by is not None:
                raise InvalidAction(f"Decision {current.id} was already confirmed by {approval.confirmed_by}")
            return {"approval": {"mode": "agent", "confirmed_by": actor.label(), "confirmed_at": now}}
        return self._change_decision("confirm", decision_id, actor, None, changes, "")

    def supersede(self, old_id: str, new: Decision, *, actor: Actor, note: str = "") -> ActionResult:
        """Replace an accepted decision with a new one.

        The new decision, the ``supersedes`` edge and the old decision's status change
        are written together or not at all. Returns ``decisions == [new, old]``.
        """
        with self._lock:
            before = self._begin("supersede", actor)
            old = self._require(before[0], old_id)
            self._require_status("supersede", old, {"accepted"})
            if any(existing.id == new.id for existing in before[0]):
                raise DecisionAlreadyExists(f"Decision {new.id} already exists")
            now = self._clock()
            replacement = Decision.model_validate({
                **new.model_dump(mode="python"),
                "schema_version": SCHEMA_VERSION, "revision": 1, "status": "accepted",
                "proposed_by": actor.label(), "decided_by": actor.label(), "decided_at": now,
                "approval": {"mode": actor.kind}, "created_at": now, "updated_at": now,
            })
            edge = Edge(source_id=replacement.id, relation=RelationType.SUPERSEDES, target_id=old.id,
                        note=note, created_by=actor.label(), created_at=now)
            self._refuse_cycle(before[1], edge)
            retired = self._revise(old, now, status="superseded")
            return self._apply("supersede", actor, now, before=before,
                               put_decisions=[replacement, retired], put_edges=[edge], note=note)

    # -------------------------------------------------------------- relationships

    def link(self, source_id: str, relation: RelationType | str, target_id: str, *, actor: Actor,
             note: str = "") -> ActionResult:
        """Relate two existing decisions. Linking an already-linked pair changes nothing."""
        with self._lock:
            before = self._begin("link", actor)
            relation = self._linkable_relation(relation)
            source = self._require(before[0], source_id)
            target = self._require(before[0], target_id)
            if source.id == target.id:
                raise InvalidAction("A decision cannot be linked to itself")
            now = self._clock()
            edge = Edge(source_id=source.id, relation=relation, target_id=target.id,
                        note=note, created_by=actor.label(), created_at=now)
            existing = next((item for item in before[1] if item.edge_id == edge.edge_id), None)
            if existing is not None:
                return ActionResult(action="link", decisions=[], edges=[existing], removed_edges=[],
                                    event=None, warnings=[])
            self._refuse_cycle(before[1], edge)
            return self._apply("link", actor, now, before=before, put_edges=[edge], note=note)

    def unlink(self, source_id: str, relation: RelationType | str, target_id: str, *,
               actor: Actor) -> ActionResult:
        """Remove a relationship. Only the edge has to exist, so dangling edges can be cleaned up."""
        with self._lock:
            before = self._begin("unlink", actor)
            relation = self._linkable_relation(relation)
            try:
                edge_id = Edge.create(source_id, relation, target_id).edge_id
            except ValidationError:
                edge_id = None
            edge = next((item for item in before[1] if item.edge_id == edge_id), None)
            if edge is None:
                raise NotFound(f"No {relation.value} relationship between {source_id!r} and {target_id!r}")
            return self._apply("unlink", actor, self._clock(), before=before, remove_edges=[edge])

    # ---------------------------------------------------------------------- reads

    def get(self, decision_id: str) -> Decision:
        decisions, _ = self._load()
        return self._require(decisions, decision_id)

    def search(self, text: str | None = None, query: DecisionQuery | None = None) -> list[Decision]:
        """Decisions matching the filters and the text, newest first.

        ``text`` is a case-insensitive substring match over title, summary, context
        and rationale. The limit is applied last, after every filter.
        """
        query = query or DecisionQuery()
        needle = (text or "").strip().lower()
        decisions, _ = self._load()
        matches = [
            decision for decision in decisions
            if self._matches_query(decision, query) and (not needle or any(
                needle in field.lower()
                for field in (decision.title, decision.summary, decision.context, decision.rationale)))
        ]
        matches.sort(key=lambda decision: decision.updated_at, reverse=True)
        return matches[:query.limit]

    def related(self, decision_id: str, *, relation: RelationType | str | None = None,
                direction: str = "both") -> list[RelatedDecision]:
        """Neighbours of a decision, described from that decision's point of view."""
        if direction not in ("outgoing", "incoming", "both"):
            raise ValueError("direction must be 'outgoing', 'incoming' or 'both'")
        wanted = None if relation is None else RelationType(relation)
        decisions, edges = self._load()
        self._require(decisions, decision_id)
        by_id = {decision.id: decision for decision in decisions}
        found: list[RelatedDecision] = []
        for edge in edges:
            if decision_id not in (edge.source_id, edge.target_id) or (wanted and edge.relation != wanted):
                continue
            other = by_id.get(edge.target_id if edge.source_id == decision_id else edge.source_id)
            if other is None:
                continue  # dangling edge: reported by validate(), not shown as a neighbour
            spec = relationship_spec(edge.relation)
            if spec.directionality == "undirected":
                seen, label = "undirected", edge.relation.value
            elif edge.source_id == decision_id:
                seen, label = "outgoing", edge.relation.value
            else:
                seen, label = "incoming", spec.reverse_query
            if direction == "both" or seen in (direction, "undirected"):
                found.append(RelatedDecision(decision=other, edge=edge, relation=edge.relation.value,
                                             direction=seen, label=label))
        found.sort(key=lambda item: (item.relation, item.decision.id))
        return found

    def history(self, decision_id: str) -> list[JournalEvent]:
        """Every journaled action that touched this decision, oldest first."""
        decisions, _ = self._load()
        self._require(decisions, decision_id)
        return [event for event in self.journal.list_all() if decision_id in event.decision_ids]

    def validate(self) -> ValidationReport:
        """Check the whole graph as it is on disk right now."""
        return self._validator.validate(*self._load())

    # -------------------------------------------------------------------- helpers

    @staticmethod
    def _matches_query(decision: Decision, query: DecisionQuery) -> bool:
        """Same filter rules as MarkdownDecisionRepository.list."""
        if query.statuses and decision.status not in {getattr(s, "value", s) for s in query.statuses}:
            return False
        if query.tags and not set(query.tags).issubset(decision.scope.tags):
            return False
        if query.component and query.component not in decision.scope.components:
            return False
        if query.path:
            wanted = query.path.rstrip("/")
            if not any(path == wanted or path.startswith(wanted + "/") or wanted.startswith(path.rstrip("/") + "/")
                       for path in decision.scope.paths):
                return False
        return True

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

    def _change_decision(self, action: str, decision_id: str, actor: Actor, expected_revision: int | None,
                         changes: Callable[[Decision, datetime], dict], note: str) -> ActionResult:
        """Shared shape of every single-decision action.

        Checks run in a fixed order: permission, load, existence, revision, then the
        action's own state rules (inside ``changes``, which raises InvalidAction).
        """
        with self._lock:
            before = self._begin(action, actor)
            current = self._require(before[0], decision_id)
            if expected_revision is not None and current.revision != expected_revision:
                raise RevisionConflict(
                    f"Decision {current.id} revision mismatch; current={current.revision}, expected={expected_revision}")
            now = self._clock()
            revised = self._revise(current, now, **changes(current, now))
            return self._apply(action, actor, now, before=before, put_decisions=[revised], note=note)

    @staticmethod
    def _revise(current: Decision, now: datetime, **changes) -> Decision:
        """A validated copy with the changes applied and the revision bumped."""
        return Decision.model_validate({
            **current.model_dump(mode="python"), **changes,
            "schema_version": SCHEMA_VERSION, "revision": current.revision + 1,
            # Never move backwards: the record may come from a machine whose clock runs ahead.
            "updated_at": max(now, current.updated_at),
        })

    @staticmethod
    def _require_status(action: str, decision: Decision, allowed: set[str]) -> None:
        if decision.status not in allowed:
            raise InvalidAction(
                f"Cannot {action} decision {decision.id}: it is {decision.status} "
                f"(allowed from: {', '.join(sorted(allowed))})")

    @staticmethod
    def _linkable_relation(relation: RelationType | str) -> RelationType:
        try:
            relation = relation if isinstance(relation, RelationType) else RelationType(relation)
        except ValueError:
            known = ", ".join(item.value for item in RelationType if item is not RelationType.SUPERSEDES)
            raise InvalidAction(f"Unknown relationship type {relation!r}; use one of: {known}") from None
        if relation is RelationType.SUPERSEDES:
            # The edge and the old decision's status must change together.
            raise InvalidAction("supersedes relationships are managed only through supersede()")
        return relation

    def _refuse_cycle(self, edges: list[Edge], candidate: Edge) -> None:
        """Explicit check: the before/after diff alone can miss a second cycle in one relation."""
        path = self._validator.would_create_cycle(edges, candidate)
        if path:
            relation = candidate.relation.value
            message = f"This would create a cycle in the {relation} graph: " + " -> ".join(path)
            raise GraphRuleViolation(message, [ValidationIssue(
                code=f"{relation}_cycle", severity="error", message=message,
                decision_ids=tuple(path[:-1]), edge_id=candidate.edge_id, cycle_path=tuple(path))])

    @staticmethod
    def _require_reason(action: str, reason: str) -> None:
        if not isinstance(reason, str) or not reason.strip():
            raise InvalidAction(f"A reason is required to {action} a decision")

    def _apply(self, action: str, actor: Actor, now: datetime, *, before: GraphState,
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
            timestamp=now, actor=actor, action=action, decision_ids=decision_ids,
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

        # The records and the journal are saved at this point. graph.json is only a
        # generated cache, so a failure to rebuild it is reported, not raised.
        try:
            self._builder.build()
        except Exception as error:
            warnings.append(ValidationIssue(
                "index_rebuild_failed", "warning",
                f"{action} was saved, but graph.json could not be rebuilt ({error}); "
                "it will be rebuilt by the next action"))
        return ActionResult(
            action=action, decisions=put_decisions, edges=put_edges,
            removed_edges=[edge.edge_id for edge in remove_edges], event=event, warnings=warnings,
        )
