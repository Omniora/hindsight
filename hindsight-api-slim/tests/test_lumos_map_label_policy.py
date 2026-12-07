"""Regression tests for the Lumos fork's type-specific map labels."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from hindsight_api import RequestContext
from hindsight_api.engine.memories.pg import retain as pg_retain
from hindsight_api.engine.retain import entity_processing, orchestrator
from hindsight_api.engine.retain.map_label_policy import retain_labels_for_type
from hindsight_api.engine.retain.types import ExtractedFact, ExtractionResult, RetainContent, TokenUsage, UserEntities
from hindsight_api.extensions import MemoryReview

MAP_LABELS = ["kind:fact", "topic:job", "icon:laptop"]
TAGS = ["scope:ROLE_A", "source:chat", *MAP_LABELS]
ENTITIES = ["乐乐", "Java", *MAP_LABELS]


@pytest.mark.parametrize("fact_type", ["world", "observation", "experience"])
def test_type_filter_is_idempotent_and_keeps_other_labels(fact_type):
    expected = TAGS[:2] if fact_type == "experience" else TAGS
    values = retain_labels_for_type(fact_type, TAGS)
    assert values == expected
    assert retain_labels_for_type(fact_type, values) == expected
    assert TAGS == ["scope:ROLE_A", "source:chat", *MAP_LABELS]


@pytest.mark.parametrize("override", [None, "experience", "world"])
async def test_shared_extraction_pipeline_applies_final_type_before_embedding(monkeypatch, override):
    facts = [
        ExtractedFact(fact_text="User wrote Java", fact_type="world", tags=list(TAGS), entities=list(ENTITIES)),
        ExtractedFact(fact_text="AI suggested Java", fact_type="experience", tags=list(TAGS), entities=list(ENTITIES)),
    ]
    extraction = ExtractionResult(facts, [], TokenUsage())
    monkeypatch.setattr(orchestrator.fact_extraction, "extract_facts_from_contents", AsyncMock(return_value=extraction))
    monkeypatch.setattr(
        orchestrator.embedding_processing, "augment_texts_with_dates", lambda facts, _: [f.fact_text for f in facts]
    )
    monkeypatch.setattr(
        orchestrator.embedding_processing, "generate_embeddings_batch", AsyncMock(return_value=[[0.1], [0.2]])
    )
    result = await orchestrator._extract_and_embed(
        [RetainContent(content="test")], None, None, None, None, override, []
    )
    assert len(result.processed_facts) == 2
    for fact, processed in zip(result.extracted_facts, result.processed_facts, strict=True):
        assert fact.fact_type == processed.fact_type
        expected_tags = TAGS[:2] if fact.fact_type == "experience" else TAGS
        expected_entities = ENTITIES[:2] if fact.fact_type == "experience" else ENTITIES
        assert fact.tags == processed.tags == expected_tags
        assert fact.entities == [entity.name for entity in processed.entities] == expected_entities


def test_caller_supplied_entities_cannot_restore_experience_map_labels():
    facts = [
        SimpleNamespace(
            fact_type=t,
            fact_text=t,
            occurred_start=None,
            mentioned_at=None,
            entities=[SimpleNamespace(name=n) for n in ENTITIES],
            content_index=0,
        )
        for t in ("world", "experience")
    ]
    supplied = UserEntities([{"text": "topic:health"}, {"text": "person:17"}, {"text": "kind:feeling"}], False)
    prepared = entity_processing._prepare_facts_for_entity_processing(facts, {0: supplied})
    names = [[e["text"] for e in row] for row in prepared.entities_per_fact]
    assert names[0] == ENTITIES + ["topic:health", "person:17", "kind:feeling"]
    assert names[1] == ENTITIES[:2] + ["person:17"]
    assert prepared.entities_per_fact[1][-1]["resolve"] is False


async def test_delta_relabel_does_not_restore_document_map_tags():
    conn = MagicMock()
    conn.fetch = AsyncMock(
        return_value=[
            {"id": "world-1", "fact_type": "world", "tags": TAGS, "metadata": {}, "observation_scopes": None},
            {
                "id": "experience-1",
                "fact_type": "experience",
                "tags": TAGS[:2],
                "metadata": {},
                "observation_scopes": None,
            },
        ]
    )
    conn.parse_json.side_effect = lambda value: value
    conn.execute = AsyncMock(return_value="UPDATE 0")
    # A new document-level map tag must apply only to World.
    new_tags = ["scope:ROLE_A", "source:chat", "topic:health"]
    await pg_retain.relabel_document_memories(
        conn=conn,
        fq_table=lambda name: name,
        bank_id="test",
        document_id="doc",
        tags=new_tags,
        metadata={},
        observation_scopes=None,
        final_tags=lambda _: new_tags,
    )
    writes = conn.execute.await_args_list
    assert any(args.args[3] == new_tags and args.args[6] == ["world-1"] for args in writes)
    assert not any(
        args.args[3] == new_tags and "AND id = ANY" in args.args[0] and "experience-1" in args.args[6]
        for args in writes
    )
    # The fallback's ID list excludes already-read rows; the type predicate must
    # prevent the world-tag UPDATE from applying to newly inserted experiences.
    assert any("fact_type <> 'experience'" in args.args[0] and args.args[3] == new_tags for args in writes)
    assert any("fact_type = 'experience'" in args.args[0] and args.args[3] == new_tags[:2] for args in writes)


@pytest.mark.parametrize("drop_all", [False, True])
async def test_review_cannot_restore_experience_map_labels(monkeypatch, drop_all):
    """Review can replace tags, but cannot restore AI experience map labels or embed dropped facts."""
    facts = [
        ExtractedFact(fact_text="User wrote Java", fact_type="world", tags=list(TAGS), entities=list(ENTITIES)),
        ExtractedFact(fact_text="AI suggested Java", fact_type="experience", tags=TAGS[:2], entities=list(ENTITIES)),
    ]
    monkeypatch.setattr(
        orchestrator.fact_extraction,
        "extract_facts_from_contents",
        AsyncMock(return_value=ExtractionResult(facts, [], TokenUsage())),
    )
    validator = SimpleNamespace(
        filter_retain_facts=AsyncMock(return_value=[MemoryReview(keep=not drop_all, tags=list(TAGS)) for _ in facts])
    )
    review = orchestrator.RetainFactFilter(validator, "test", RequestContext())

    def augment(reviewed, _):
        for fact in reviewed:
            if fact.fact_type == "experience":
                assert fact.tags == TAGS[:2]
                assert fact.entities == ENTITIES[:2]
        return [fact.fact_text for fact in reviewed]

    monkeypatch.setattr(orchestrator.embedding_processing, "augment_texts_with_dates", augment)
    embed = AsyncMock(return_value=[[0.1], [0.2]])
    monkeypatch.setattr(orchestrator.embedding_processing, "generate_embeddings_batch", embed)
    result = await orchestrator._extract_and_embed(
        [RetainContent(content="test")],
        None,
        None,
        None,
        None,
        None,
        [],
        fact_filter=review,
        document_id="doc-review",
    )
    validator.filter_retain_facts.assert_awaited_once()
    assert validator.filter_retain_facts.await_args.args[0].document_id == "doc-review"
    if drop_all:
        assert result.extracted_facts == result.processed_facts == []
        embed.assert_not_awaited()
    else:
        assert len(result.processed_facts) == 2
        assert result.processed_facts[0].tags == TAGS
        assert result.processed_facts[1].tags == TAGS[:2]
        embed.assert_awaited_once()
