"""Local Lumos relation cursor and authorization regression tests."""

import base64
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from hindsight_api import RequestContext
from hindsight_api.engine.memory_engine import MemoryEngine
from hindsight_api.engine.memory_relations import MemoryRelation, MemoryRelationsRequest
from hindsight_api.extensions.operation_validator import BankReadOperation, OperationValidationError, ValidationResult


def test_cursor_bound_to_bank_and_filters():
    a, b = uuid4(), uuid4()
    request = MemoryRelationsRequest(memory_ids=[a, b], limit=1)
    edge = MemoryRelation(source_id=a, target_id=b, type="caused_by", weight=0.9)
    cursor = request.next_cursor("bank-a", edge)
    next_page = request.model_copy(update={"cursor": cursor, "memory_ids": [b, a], "limit": 2})
    assert next_page.after("bank-a") == (a, b, "caused_by")
    with pytest.raises(ValueError, match="cursor"):
        next_page.after("bank-b")
    with pytest.raises(ValueError, match="cursor"):
        next_page.model_copy(update={"tags": ["scope:shared"]}).after("bank-a")
    with pytest.raises(ValueError, match="cursor"):
        next_page.model_copy(update={"cursor": "!!!"}).after("bank-a")
    bad = base64.urlsafe_b64encode(
        json.dumps([request.query_key("bank-a"), 123, str(b), "caused_by"]).encode()
    ).decode()
    with pytest.raises(ValueError, match="cursor"):
        next_page.model_copy(update={"cursor": bad}).after("bank-a")


def test_observation_fact_type_allowed_and_bound_in_cursor():
    a, b = uuid4(), uuid4()
    request = MemoryRelationsRequest(memory_ids=[a, b], fact_types=["observation"], limit=1)
    edge = MemoryRelation(source_id=a, target_id=b, type="semantic", weight=0.8)
    cursor = request.next_cursor("bank-a", edge)
    assert request.model_copy(update={"cursor": cursor}).after("bank-a") == (a, b, "semantic")
    with pytest.raises(ValueError, match="cursor"):
        request.model_copy(update={"cursor": cursor, "fact_types": ["world"]}).after("bank-a")
    all_types = MemoryRelationsRequest(memory_ids=[a], fact_types=["world", "experience", "observation"])
    assert all_types.fact_types == ["world", "experience", "observation"]


async def test_relation_reuses_graph_authorization_and_denies_before_store_access():
    validator = SimpleNamespace(validate_bank_read=AsyncMock(return_value=ValidationResult.reject("denied", 403)))
    engine = SimpleNamespace(
        _operation_validator=validator,
        _authenticate_tenant=AsyncMock(),
        _tag_scope=AsyncMock(),
        _require_bank_exists=AsyncMock(),
        _get_backend=AsyncMock(),
    )
    engine._validate_operation = MemoryEngine._validate_operation.__get__(engine)
    engine._authorize_bank_read = MemoryEngine._authorize_bank_read.__get__(engine)
    with pytest.raises(OperationValidationError) as exc:
        await MemoryEngine.get_memory_relations(
            engine, "bank-a", MemoryRelationsRequest(memory_ids=[uuid4()]), request_context=RequestContext()
        )
    assert exc.value.status_code == 403
    ctx = validator.validate_bank_read.await_args.args[0]
    assert ctx.operation == BankReadOperation.GET_GRAPH_DATA
    assert ctx.bank_id == "bank-a"
    engine._authenticate_tenant.assert_awaited_once()
    engine._tag_scope.assert_not_awaited()
    engine._require_bank_exists.assert_not_awaited()
    engine._get_backend.assert_not_awaited()
