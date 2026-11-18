"""Repository contract and filesystem implementation for canonical edge files."""
from __future__ import annotations
import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Protocol, runtime_checkable
from decigraph.graph.models import Edge
from decigraph.repositories.errors import DecisionAlreadyExists, CorruptDecisionFile

@runtime_checkable
class EdgeRepository(Protocol):
    def path_for(self, edge_id: str) -> Path:
        return self._path_for(edge_id)

    def create(self, edge: Edge) -> Edge: ...
    def get(self, edge_id: str) -> Edge | None: ...
    def list_all(self) -> list[Edge]: ...

def serialize_edge(edge: Edge) -> str:
    """The exact text stored in an edge file."""
    return json.dumps(edge.model_dump(mode="json"), ensure_ascii=False, indent=2, sort_keys=True) + "\n"

class JSONEdgeRepository:
    def __init__(self, repository_root: str | Path, directory_name: str = ".decisions") -> None:
        self.repository_root = Path(repository_root).expanduser().resolve()
        self.storage_dir = self.repository_root / directory_name / "graph" / "edges"
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def _path_for(self, edge_id: str) -> Path:
        if not edge_id.startswith("edge_") or len(edge_id) != 37:
            raise ValueError("invalid DeciGraph edge ID")
        return self.storage_dir / f"{edge_id}.json"

    def path_for(self, edge_id: str) -> Path:
        return self._path_for(edge_id)

    def create(self, edge: Edge) -> Edge:
        with self._lock:
            path = self._path_for(edge.edge_id)
            if path.exists():
                existing = self.get(edge.edge_id)
                if existing == edge: return existing
                raise DecisionAlreadyExists(f"Edge ID collision for {edge.edge_id}")
            self._write_atomic(edge, path)
            return edge

    def get(self, edge_id: str) -> Edge | None:
        path = self._path_for(edge_id)
        with self._lock:
            if not path.exists(): return None
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                edge = Edge.model_validate(payload)
            except Exception as exc:
                raise CorruptDecisionFile(f"Could not parse edge file {path}: {exc}") from exc
            if edge.edge_id != path.stem:
                raise CorruptDecisionFile(f"Filename edge ID does not match record in {path}")
            return edge

    def list_all(self) -> list[Edge]:
        with self._lock:
            edges = [self.get(path.stem) for path in sorted(self.storage_dir.glob("edge_*.json"))]
        return [edge for edge in edges if edge is not None]

    @staticmethod
    def _write_atomic(edge: Edge, destination: Path) -> None:
        fd, temp_name = tempfile.mkstemp(prefix=f".{edge.edge_id}.", suffix=".tmp", dir=destination.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(serialize_edge(edge))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, destination)
        except Exception:
            try: os.unlink(temp_name)
            except FileNotFoundError: pass
            raise
