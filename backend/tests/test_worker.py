import asyncio

import pytest
from app.worker import run_concurrently


@pytest.mark.asyncio
async def test_runs_items_side_by_side_up_to_the_limit():
    running, most_at_once, done = 0, 0, []

    async def handle(item):
        nonlocal running, most_at_once
        running += 1
        most_at_once = max(most_at_once, running)
        await asyncio.sleep(0.05)  # stands in for waiting on the AI provider
        running -= 1
        done.append(item)

    started = asyncio.get_running_loop().time()
    await run_concurrently(handle, range(10), limit=5)
    elapsed = asyncio.get_running_loop().time() - started

    assert sorted(done) == list(range(10))
    assert most_at_once == 5
    assert elapsed < 0.3  # two rounds of 0.05 s, not ten in a row (0.5 s)


@pytest.mark.asyncio
async def test_a_failure_is_raised_so_the_batch_is_not_committed():
    async def handle(item):
        if item == 3:
            raise RuntimeError("database unavailable")
        await asyncio.sleep(0.01)

    with pytest.raises(ExceptionGroup) as caught:
        await run_concurrently(handle, range(5), limit=5)
    assert caught.group_contains(RuntimeError)
