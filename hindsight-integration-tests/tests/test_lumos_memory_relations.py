"""Opt-in live test against an isolated Lumos Hindsight instance (never a user bank)."""

import json
import os
import urllib.error
import urllib.request
import uuid

import pytest

URL = os.environ.get("LUMOS_RELATION_TEST_URL")
pytestmark = pytest.mark.skipif(not URL, reason="requires explicitly isolated LUMOS_RELATION_TEST_URL")


def test_relations_live():
    banks = ["lumos-relations-" + uuid.uuid4().hex for _ in range(2)]
    created = []

    def call(bank, method, suffix="", data=None, status=200):
        request = urllib.request.Request(
            URL.rstrip("/") + "/v1/default/banks/" + bank + suffix,
            data=json.dumps(data, ensure_ascii=False).encode() if data is not None else None,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=90) as res:
                assert status <= res.status < 300, (status, res.status)
                return json.load(res)
        except urllib.error.HTTPError as exc:
            assert exc.code == status, (suffix, exc.code, exc.read().decode()[:600])
            return None

    def relations(bank, **body):
        return call(bank, "POST", "/memories/relations", body)

    try:
        ids = []
        for bank in banks:
            call(bank, "PUT", "", {"enable_observations": False, "retain_extraction_mode": "verbatim"})
            created.append(bank)
            call(
                bank,
                "POST",
                "/memories",
                {
                    "items": [
                        {
                            "document_id": key,
                            "content": txt,
                            "tags": ["topic:job", "scope:" + scope],
                            "timestamp": "2026-11-25T08:00:00Z",
                        }
                        for key, scope, txt in [
                            ("a", "shared", "蓝桥支付项目使用Java开发订单回调接口。"),
                            ("b", "shared", "蓝桥支付项目使用Java完成订单回调接口测试。"),
                            ("c", "ROLE_B", "蓝桥支付项目使用Java修复订单回调接口签名问题。"),
                        ]
                    ]
                },
            )
            units = call(bank, "GET", "/memories/list?type=world&limit=100")["items"]
            ids.append({x["document_id"]: x["id"] for x in units})
        a, b = banks
        own = list(ids[0].values())
        foreign = list(ids[1].values())
        # A deterministic causal fixture is optional and may run only on a dedicated
        # disposable DB. It checks native direction, not the LLM's extraction quality.
        seed_causal = os.environ.get("LUMOS_RELATION_TEST_ISOLATED_SQL") == "1"
        if seed_causal:
            import asyncio
            from urllib.parse import urlsplit

            import asyncpg
            from hindsight_api.engine.memories.pg.relations import query_relations
            from hindsight_api.engine.memory_relations import MemoryRelationsRequest
            from hindsight_api.engine.search.tags import TagGroupLeaf

            async def seed_and_check_scope():
                dsn = os.environ["HINDSIGHT_API_DATABASE_URL"]
                parsed = urlsplit(dsn)
                assert (parsed.hostname or "").startswith("lumos-rel-") and parsed.path == "/poc"
                assert all(bank.startswith("lumos-relations-") for bank in banks)
                conn = await asyncpg.connect(dsn)
                try:
                    await conn.execute(
                        "INSERT INTO memory_links (from_unit_id,to_unit_id,link_type,weight,bank_id) VALUES ($1,$2,$3,$4,$5)",
                        uuid.UUID(ids[0]["b"]),
                        uuid.UUID(ids[0]["a"]),
                        "caused_by",
                        0.93,
                        a,
                    )
                    scope = [TagGroupLeaf(tags=["scope:shared"], match="all_strict")]
                    request = MemoryRelationsRequest(memory_ids=own + foreign)
                    authorized = await query_relations(
                        conn=conn, fq_table=lambda n: n, bank_id=a, request=request, tag_groups=scope
                    )
                    assert {str(m.memory_id) for m in authorized.memory_entities} == {ids[0]["a"], ids[0]["b"]}
                    assert all(
                        str(e.source_id) in (ids[0]["a"], ids[0]["b"])
                        and str(e.target_id) in (ids[0]["a"], ids[0]["b"])
                        for e in authorized.relations
                    )
                    conflicting = await query_relations(
                        conn=conn,
                        fq_table=lambda n: n,
                        bank_id=a,
                        request=request.model_copy(update={"tags": ["scope:ROLE_B"]}),
                        tag_groups=scope,
                    )
                    assert not conflicting.relations and not conflicting.memory_entities
                    print("PASS database tag authorization AND caller filters")
                finally:
                    await conn.close()

            asyncio.run(seed_and_check_scope())

        full = relations(a, memory_ids=own, limit=2000)
        if seed_causal:
            causal = relations(a, memory_ids=[ids[0]["a"]], target_memory_ids=[ids[0]["b"]], link_types=["caused_by"])
            assert len(causal["relations"]) == 1
            edge = causal["relations"][0]
            assert (edge["source_id"], edge["target_id"], edge["type"]) == (ids[0]["b"], ids[0]["a"], "caused_by")
            assert abs(edge["weight"] - 0.93) < 1e-6
            print("PASS seeded native causal direction")
        assert len(full["relations"]) >= 3, full
        assert {m["memory_id"] for m in full["memory_entities"]} == set(own)
        assert any(m["entities"] for m in full["memory_entities"])
        assert all(e["source_id"] != e["target_id"] for e in full["relations"])

        def key(e):
            return e["source_id"], e["target_id"], e["type"]

        assert len({key(e) for e in full["relations"]}) == len(full["relations"])
        # Read the same query with stable keyset pagination.
        cursor = None
        pages = []
        while True:
            page = relations(a, memory_ids=own[::-1], limit=2, cursor=cursor, include_entities=False)
            assert not page["memory_entities"]
            pages.extend(page["relations"])
            if not page["has_more"]:
                assert page["next_cursor"] is None
                break
            assert page["next_cursor"] != cursor
            cursor = page["next_cursor"]
            assert len(pages) <= len(full["relations"])
        assert pages == full["relations"]
        first = relations(a, memory_ids=own, limit=1)
        assert first["has_more"]
        call(a, "POST", "/memories/relations", {"memory_ids": [own[0]], "cursor": first["next_cursor"]}, 400)
        mixed = relations(a, memory_ids=own + foreign)
        assert mixed == full
        assert not relations(a, memory_ids=own, fact_types=["experience"])["memory_entities"]
        call(b, "POST", "/memories/relations", {"memory_ids": own, "cursor": first["next_cursor"]}, 400)
        cross = relations(a, memory_ids=own, target_memory_ids=foreign)
        assert cross["relations"] == []
        assert {m["memory_id"] for m in cross["memory_entities"]} == set(own)
        shared = relations(a, memory_ids=own + foreign, tags=["scope:shared"])
        allowed = {ids[0]["a"], ids[0]["b"]}
        assert {m["memory_id"] for m in shared["memory_entities"]} == allowed
        assert shared["relations"] and all(
            e["source_id"] in allowed and e["target_id"] in allowed for e in shared["relations"]
        )
        directional = relations(a, memory_ids=[ids[0]["a"]], target_memory_ids=[ids[0]["b"]])
        assert directional["relations"] == [e for e in full["relations"] if {e["source_id"], e["target_id"]} == allowed]
        assert directional["relations"]
        only_semantic = relations(a, memory_ids=own, link_types=["semantic"])
        assert only_semantic["relations"] == [e for e in full["relations"] if e["type"] == "semantic"]
        call(a, "POST", "/memories/relations", {"memory_ids": ["not-uuid"]}, 422)
        call(a, "POST", "/memories/relations", {"memory_ids": own, "limit": 0}, 422)
        call(a, "PATCH", "/memories/" + ids[0]["c"], {"state": "invalidated", "reason": "POC"})
        invalidated = relations(a, memory_ids=own)
        assert {m["memory_id"] for m in invalidated["memory_entities"]} == allowed
        assert all(e["source_id"] in allowed and e["target_id"] in allowed for e in invalidated["relations"])
        call(a, "DELETE", "/documents/b")
        after = relations(a, memory_ids=own)
        assert after["relations"] == []
        assert {m["memory_id"] for m in after["memory_entities"]} == {ids[0]["a"]}
        print(
            "LIVE_RELATIONS",
            json.dumps(
                {
                    "edges": len(full["relations"]),
                    "types": sorted({e["type"] for e in full["relations"]}),
                    "pages": (len(pages) + 1) // 2,
                    "memberships": len(full["memory_entities"]),
                    "shared_edges": len(shared["relations"]),
                    "cross_edges": len(cross["relations"]),
                    "after_delete": len(after["relations"]),
                }
            ),
        )
    finally:
        for bank in created:
            call(bank, "DELETE")
        print("CLEANUP_BANKS", len(created))


if __name__ == "__main__":
    if not URL:
        raise RuntimeError("LUMOS_RELATION_TEST_URL required")
    test_relations_live()
