"""Lumos local-fork contract for bounded, directed memory relations."""

import base64
import hashlib
import json
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

LinkType = Literal["semantic", "temporal", "caused_by", "causes"]
FactType = Literal["world", "experience", "observation"]


class MemoryRelationsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    memory_ids: list[UUID] = Field(min_length=1, max_length=1000)
    target_memory_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=1000)
    link_types: list[LinkType] = Field(
        default_factory=lambda: ["semantic", "temporal", "caused_by", "causes"], min_length=1, max_length=4
    )
    fact_types: list[FactType] = Field(default_factory=lambda: ["world"], min_length=1, max_length=3)
    tags: list[str] | None = Field(default=None, max_length=100)
    tags_match: Literal["all_strict", "any_strict"] = "all_strict"
    include_entities: bool = True
    limit: int = Field(default=500, ge=1, le=2000)
    cursor: str | None = Field(default=None, max_length=1024)

    def query_key(self, bank_id: str) -> str:
        fields = [
            bank_id,
            sorted({str(x) for x in self.memory_ids}),
            sorted({str(x) for x in self.target_memory_ids or self.memory_ids}),
            sorted(set(self.link_types)),
            sorted(set(self.fact_types)),
            sorted(set(self.tags or [])),
            self.tags_match,
        ]
        return hashlib.sha256(json.dumps(fields, separators=(",", ":")).encode()).hexdigest()

    def after(self, bank_id: str) -> tuple[UUID | None, UUID | None, str | None]:
        if self.cursor is None:
            return None, None, None
        try:
            key, a, b, t = json.loads(base64.b64decode(self.cursor, altchars=b"-_", validate=True))
            if not all(isinstance(v, str) for v in (key, a, b, t)):
                raise ValueError("cursor fields must be strings")
            if key != self.query_key(bank_id) or t not in self.link_types:
                raise ValueError("cursor does not match query")
            return UUID(a), UUID(b), t
        except (ValueError, TypeError, UnicodeError) as exc:
            raise ValueError("invalid or mismatched relation cursor") from exc

    def next_cursor(self, bank_id: str, edge: "MemoryRelation") -> str:
        return base64.urlsafe_b64encode(
            json.dumps(
                [self.query_key(bank_id), str(edge.source_id), str(edge.target_id), edge.type], separators=(",", ":")
            ).encode()
        ).decode()


class MemoryRelation(BaseModel):
    source_id: UUID
    target_id: UUID
    type: LinkType
    weight: float


class RelationEntity(BaseModel):
    entity_id: UUID
    canonical_name: str
    entity_kind: str


class MemoryEntityMembership(BaseModel):
    memory_id: UUID
    entities: list[RelationEntity]


class MemoryRelationsResponse(BaseModel):
    relations: list[MemoryRelation]
    memory_entities: list[MemoryEntityMembership]
    has_more: bool
    next_cursor: str | None
