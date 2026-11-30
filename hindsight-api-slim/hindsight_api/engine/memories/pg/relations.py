"""Bounded relation queries over live, authorized PostgreSQL memory rows."""

from ...memory_relations import (
    MemoryEntityMembership,
    MemoryRelation,
    MemoryRelationsRequest,
    MemoryRelationsResponse,
    RelationEntity,
)
from ...search.tags import build_tag_filter_clause


async def query_relations(*, conn, fq_table, bank_id, request: MemoryRelationsRequest, tag_groups):
    a, b, t = request.after(bank_id)
    sources = sorted(set(request.memory_ids))
    targets = sorted(set(request.target_memory_ids or sources))
    all_ids = sorted(set(sources) | set(targets))
    units = fq_table("memory_units")
    links = fq_table("memory_links")
    postings = fq_table("unit_entities")
    entities = fq_table("entities")

    def visible(offset):
        f = build_tag_filter_clause(request.tags, request.tags_match, tag_groups, param_offset=offset)
        return (
            f"SELECT id FROM {units} WHERE bank_id = $1 AND id = ANY($2::uuid[]) "
            f"AND fact_type = ANY($3::text[]) {f.sql}",
            f.params,
        )

    visible_sql, params = visible(11)
    # Both directions are selected, but each edge retains its native direction.
    # Group before keyset pagination to remove duplicate edges without losing weights.
    async with conn.transaction():
        await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        rows = await conn.fetch(
            f"""
            WITH visible AS ({visible_sql})
            SELECT l.from_unit_id AS source_id, l.to_unit_id AS target_id,
                   l.link_type AS type, MAX(l.weight) AS weight
            FROM {links} l
            JOIN visible x ON x.id = l.from_unit_id
            JOIN visible y ON y.id = l.to_unit_id
            WHERE l.bank_id = $1 AND l.from_unit_id <> l.to_unit_id
              AND l.link_type = ANY($6::text[])
              AND ((l.from_unit_id = ANY($4::uuid[]) AND l.to_unit_id = ANY($5::uuid[]))
                OR (l.from_unit_id = ANY($5::uuid[]) AND l.to_unit_id = ANY($4::uuid[])))
              AND ($7::uuid IS NULL OR (l.from_unit_id, l.to_unit_id, l.link_type) > ($7::uuid, $8::uuid, $9::text))
            GROUP BY l.from_unit_id, l.to_unit_id, l.link_type
            ORDER BY l.from_unit_id, l.to_unit_id, l.link_type
            LIMIT $10
            """,
            bank_id,
            all_ids,
            request.fact_types,
            sources,
            targets,
            request.link_types,
            a,
            b,
            t,
            request.limit + 1,
            *params,
        )
        result = [MemoryRelation(**dict(row)) for row in rows[: request.limit]]
        membership = []
        if request.include_entities:
            visible_sql, params = visible(4)
            rows2 = await conn.fetch(
                f"""
                WITH visible AS ({visible_sql})
                SELECT v.id AS memory_id, e.id AS entity_id, e.canonical_name, e.entity_kind
                FROM visible v
                LEFT JOIN {postings} u ON u.unit_id = v.id
                LEFT JOIN {entities} e ON e.id = u.entity_id AND e.bank_id = $1
                ORDER BY v.id, e.id
                """,
                bank_id,
                all_ids,
                request.fact_types,
                *params,
            )
            by_id = {}
            for row in rows2:
                items = by_id.setdefault(row["memory_id"], [])
                if row["entity_id"] is not None:
                    entity = RelationEntity(
                        entity_id=row["entity_id"], canonical_name=row["canonical_name"], entity_kind=row["entity_kind"]
                    )
                    if entity not in items:
                        items.append(entity)
            membership = [MemoryEntityMembership(memory_id=mid, entities=items) for mid, items in by_id.items()]
    more = len(rows) > request.limit
    return MemoryRelationsResponse(
        relations=result,
        memory_entities=membership,
        has_more=more,
        next_cursor=request.next_cursor(bank_id, result[-1]) if more else None,
    )
