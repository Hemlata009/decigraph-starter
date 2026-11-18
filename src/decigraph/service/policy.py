"""Per-project rules for which actor may perform which action."""
from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import StrictBool, ValidationError

from decigraph.schema import StrictModel
from decigraph.service.actors import Actor, ActorKind
from decigraph.service.errors import InvalidConfig, PolicyViolation

CONFIG_FILENAME = "config.yaml"

_OPEN_TO_ALL = frozenset({"propose", "link", "unlink"})
_HUMAN_ONLY = frozenset({"reject", "deprecate", "confirm"})
_AGENT_IF_ALLOWED = frozenset({"accept", "supersede"})


class DecisionPolicy(StrictModel):
    allow_agent_accept: StrictBool = True

    @classmethod
    def load(cls, base_dir: Path) -> "DecisionPolicy":
        """Read ``config.yaml`` from the ``.decisions`` directory; defaults apply if it is missing."""
        path = Path(base_dir) / CONFIG_FILENAME
        if not path.exists():
            return cls()
        try:
            payload = yaml.safe_load(path.read_text(encoding="utf-8"))
            if payload is None:
                return cls()
            if not isinstance(payload, dict):
                raise ValueError("the file must contain key: value settings")
            return cls.model_validate(payload)
        except (yaml.YAMLError, ValidationError, ValueError, OSError) as exc:
            raise InvalidConfig(f"Invalid settings in {path}: {exc}") from exc

    def check(self, action: str, actor: Actor) -> None:
        """Raise PolicyViolation if ``actor`` may not perform ``action``."""
        if action not in _OPEN_TO_ALL | _HUMAN_ONLY | _AGENT_IF_ALLOWED:
            raise ValueError(f"unknown action: {action}")
        if actor.kind == ActorKind.HUMAN.value or action in _OPEN_TO_ALL:
            return
        if action in _HUMAN_ONLY:
            raise PolicyViolation(f"Only a human may {action} a decision; {actor.label()} is an agent")
        if not self.allow_agent_accept:
            raise PolicyViolation(f"Agents may not {action} decisions in this project (allow_agent_accept is false)")
