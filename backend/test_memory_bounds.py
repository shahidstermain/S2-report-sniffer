"""Bounded caches, memory diagnostics and cache release on report delete."""
import asyncio
import json
import os
import time

import pytest

from bounded_cache import BoundedLRUCache
from monitoring import process_memory_stats
from storage import LocalReportStore, _payload_cache_bytes, _payload_cache_entries
from storage_retention import sweep_stale_temp_dirs


def test_cache_evicts_least_recently_used_when_entry_limit_is_exceeded():
    evicted = []
    cache = BoundedLRUCache(max_entries=2, max_bytes=1000, on_evict=lambda k, v: evicted.append(k))
    cache.put("a", 1, 10)
    cache.put("b", 2, 10)
    assert cache.get("a") == 1  # a becomes most recent
    cache.put("c", 3, 10)
    assert evicted == ["b"]
    assert "a" in cache and "c" in cache and "b" not in cache
    assert cache.stats()["evictions"] == 1


def test_cache_evicts_until_estimated_bytes_fit():
    cache = BoundedLRUCache(max_entries=10, max_bytes=100)
    for key in "abcd":
        cache.put(key, key, 40)
    stats = cache.stats()
    assert stats["approx_bytes"] <= 100
    assert stats["entries"] == 2
    assert stats["evictions"] == 2
    assert list(k for k in "abcd" if k in cache) == ["c", "d"]


def test_cache_rejects_single_value_larger_than_budget_and_keeps_others():
    cache = BoundedLRUCache(max_entries=4, max_bytes=100)
    cache.put("keep", 1, 50)
    assert cache.put("huge", 2, 101) is False
    assert "huge" not in cache and "keep" in cache
    assert cache.stats()["rejected_oversize"] == 1


def test_cache_replacing_a_key_does_not_double_count_bytes():
    cache = BoundedLRUCache(max_entries=4, max_bytes=100)
    cache.put("a", 1, 60)
    cache.put("a", 2, 60)
    assert cache.stats()["approx_bytes"] == 60
    assert cache.get("a") == 2


def test_cache_pop_and_clear_release_bytes_and_notify():
    evicted = []
    cache = BoundedLRUCache(max_entries=4, max_bytes=100, on_evict=lambda k, v: evicted.append(k))
    cache.put("a", 1, 30)
    cache.put("b", 2, 30)
    assert cache.pop("a") == 1
    assert cache.stats()["approx_bytes"] == 30
    cache.clear()
    assert evicted == ["b"]
    assert cache.stats() == {**cache.stats(), "entries": 0, "approx_bytes": 0}


def test_cache_rejects_non_positive_limits():
    with pytest.raises(ValueError):
        BoundedLRUCache(max_entries=0, max_bytes=10)
    with pytest.raises(ValueError):
        BoundedLRUCache(max_entries=1, max_bytes=0)


def test_cache_limits_come_from_environment_with_safe_fallbacks(monkeypatch):
    monkeypatch.setenv("S2RS_PAYLOAD_CACHE_ENTRIES", "3")
    monkeypatch.setenv("S2RS_PAYLOAD_CACHE_MB", "1")
    assert _payload_cache_entries() == 3
    assert _payload_cache_bytes() == 1024 * 1024
    monkeypatch.setenv("S2RS_PAYLOAD_CACHE_ENTRIES", "bogus")
    monkeypatch.setenv("S2RS_PAYLOAD_CACHE_MB", "bogus")
    assert _payload_cache_entries() == 10
    assert _payload_cache_bytes() == 256 * 1024 * 1024


def test_store_payload_cache_is_byte_bounded_and_released_on_delete(tmp_path, monkeypatch):
    monkeypatch.setenv("S2RS_PAYLOAD_CACHE_MB", "1")  # ~256 KB of JSON at the 4x factor
    store = LocalReportStore(tmp_path / "data")
    ids = [f"00000000-0000-4000-8000-00000000000{i}" for i in range(4)]
    big = {"blob": "x" * 150_000}  # ~600 KB estimated each: only one fits in 1 MB

    async def run():
        for report_id in ids:
            await store.create_report_stub(report_id, f"report-{report_id[:8]}", 1024, "tar.gz")
            await store.write_report_payload(report_id, dict(big))
        stats = store.memory_stats()
        assert stats["approx_bytes"] <= stats["max_bytes"]
        assert stats["entries"] == 1
        assert stats["evictions"] >= 3
        survivor = ids[-1]
        assert await store.read_report_payload(survivor) == big
        assert await store.delete_report(survivor) is True
        assert store.memory_stats()["entries"] == 0
        assert store.memory_stats()["approx_bytes"] == 0

    asyncio.run(run())


def test_process_memory_stats_reports_numbers_only():
    stats = process_memory_stats()
    assert set(stats) == {"rss_bytes", "peak_rss_bytes"}
    assert all(value is None or (isinstance(value, int) and value > 0) for value in stats.values())
    assert "/" not in json.dumps(stats)


def test_startup_temp_sweep_only_removes_old_app_scratch_dirs(tmp_path):
    def make(name, age_seconds):
        path = tmp_path / name
        path.mkdir()
        (path / "payload.bin").write_bytes(b"x" * 64)
        stamp = time.time() - age_seconds
        os.utime(path, (stamp, stamp))
        return path

    old_parse = make("sdb_report_old", 7200)
    old_spool = make("s2rs-tracelog-old", 7200)
    young = make("sdb_report_young", 5)
    foreign = make("someone-elses-dir", 7200)
    link_target = make("sdb_report_target_young", 5)
    (tmp_path / "s2rs-tracelog-link").symlink_to(link_target, target_is_directory=True)

    freed = sweep_stale_temp_dirs(tmp_path, max_age_seconds=3600.0)

    assert freed >= 128
    assert not old_parse.exists() and not old_spool.exists()
    assert young.exists() and foreign.exists() and link_target.exists()
    assert (tmp_path / "s2rs-tracelog-link").is_symlink()
