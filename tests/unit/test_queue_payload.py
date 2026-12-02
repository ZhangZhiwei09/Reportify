from __future__ import annotations

import json
from uuid import uuid4

from reportify.core.queue import run_request_from_payload, run_request_payload
from reportify.modules.runtime.schemas import RunRequest


def _request(**overrides) -> RunRequest:
    base: dict = {
        "conversation_id": uuid4(),
        "task_id": uuid4(),
        "user_message_id": uuid4(),
    }
    base.update(overrides)
    return RunRequest(**base)


def test_round_trip_preserves_every_field() -> None:
    request = _request(
        trigger="scheduled",
        skill_names=("alpha", "beta"),
        template_name="weekly",
        model_overrides={"temperature": 0},
        idempotency_key="schedule:1:2",
        schedule_id=uuid4(),
    )

    restored = run_request_from_payload(run_request_payload(request))

    assert restored == request


def test_round_trip_defaults() -> None:
    restored = run_request_from_payload(run_request_payload(_request()))

    assert restored.trigger == "interactive"
    assert restored.skill_names == ()
    assert restored.schedule_id is None
    assert restored.model_overrides == {}


def test_payload_is_json_serialisable() -> None:
    payload = run_request_payload(_request(skill_names=("a",)))

    assert json.loads(json.dumps(payload)) == payload
