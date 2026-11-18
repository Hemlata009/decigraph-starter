import pytest
from pydantic import ValidationError
from decigraph.service.actors import Actor
from decigraph.service.errors import InvalidConfig, PolicyViolation
from decigraph.service.policy import DecisionPolicy

HUMAN, AGENT = Actor.human("divyam"), Actor.agent("claude-code")
EVERYONE = ["propose", "link", "unlink"]
HUMAN_ONLY = ["reject", "deprecate", "confirm"]
SWITCHED = ["accept", "supersede"]

def test_actor_label_and_id_rules():
    assert HUMAN.label() == "human:divyam" and AGENT.label() == "agent:claude-code"
    for bad in ("", "has space", "a:b"):
        with pytest.raises(ValidationError):
            Actor.human(bad)

def test_default_policy_permissions():
    policy = DecisionPolicy()
    for action in EVERYONE + HUMAN_ONLY + SWITCHED:
        policy.check(action, HUMAN)
    for action in EVERYONE + SWITCHED:
        policy.check(action, AGENT)
    for action in HUMAN_ONLY:
        with pytest.raises(PolicyViolation):
            policy.check(action, AGENT)

def test_agent_accept_can_be_switched_off():
    policy = DecisionPolicy(allow_agent_accept=False)
    for action in SWITCHED:
        policy.check(action, HUMAN)
        with pytest.raises(PolicyViolation):
            policy.check(action, AGENT)

def test_unknown_action_is_a_programming_error():
    with pytest.raises(ValueError):
        DecisionPolicy().check("explode", HUMAN)

def test_load_defaults_when_file_or_key_missing(tmp_path):
    assert DecisionPolicy.load(tmp_path).allow_agent_accept is True
    (tmp_path / "config.yaml").write_text("", encoding="utf-8")
    assert DecisionPolicy.load(tmp_path).allow_agent_accept is True

def test_load_reads_switch(tmp_path):
    (tmp_path / "config.yaml").write_text("allow_agent_accept: false\n", encoding="utf-8")
    assert DecisionPolicy.load(tmp_path).allow_agent_accept is False

@pytest.mark.parametrize("text", ["allow_agent_accept: maybe\n", "- a list\n", "a: [unclosed\n", "unknown_key: 1\n"])
def test_bad_config_raises_invalid_config(tmp_path, text):
    (tmp_path / "config.yaml").write_text(text, encoding="utf-8")
    with pytest.raises(InvalidConfig, match="config.yaml"):
        DecisionPolicy.load(tmp_path)
