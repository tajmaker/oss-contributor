from datetime import timedelta

import pytest
from conftest import KEY

from oss_contributor import storage
from oss_contributor.analysis import Issue


@pytest.mark.parametrize("include_inactive", [False, True])
def test_limited_ranking_matches_full_order(upstream, run, tmp_path, include_inactive):
    first = Issue.model_validate_json(run("analyze", KEY))
    records = [
        first.model_copy(
            update={
                "number": i,
                "state": "closed" if i % 5 == 0 else "open",
                "checked": first.checked - timedelta(days=i % 10),
                "claim_signal": i % 3 == 0,
                "rules": first.rules.model_copy(
                    update={"ai": "prohibited" if i % 11 == 0 else "review"}
                ),
            }
        )
        for i in reversed(range(1, 101))
    ]
    with storage.database(tmp_path / "cache.db") as conn:
        storage.save(conn, records)
        full = storage.ranked(conn, include_inactive=include_inactive)
        for limit in (1, 10, 30, 200):
            top = storage.ranked(conn, include_inactive=include_inactive, limit=limit)
            assert [i.key for i in top] == [i.key for i in full[:limit]]
