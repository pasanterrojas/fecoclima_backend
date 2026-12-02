import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app import worker


async def test_job_is_reloaded_after_handler_rollback(monkeypatch):
    job_id = uuid4()
    expired = False

    class Job:
        job_type = 'PLOT_REPORT'
        attempts = 1

        @property
        def id(self):
            if expired:
                raise RuntimeError('Expired ORM attribute must not be read')
            return job_id

    fresh_job = SimpleNamespace(id=job_id)
    db = SimpleNamespace(rollback=AsyncMock(), get=AsyncMock(return_value=fresh_job))

    class Session:
        async def __aenter__(self):
            return db

        async def __aexit__(self, *args):
            return False

    async def failing_handler(*args):
        nonlocal expired
        expired = True
        raise ValueError('PDF failed after database rollback')

    monkeypatch.setattr(worker, 'AsyncSessionLocal', Session)
    monkeypatch.setattr(worker, 'release_stale_jobs', AsyncMock(return_value=0))
    monkeypatch.setattr(worker, 'claim_job', AsyncMock(side_effect=[Job(), asyncio.CancelledError()]))
    monkeypatch.setattr(worker, 'handle_job', failing_handler)
    failed = AsyncMock()
    monkeypatch.setattr(worker, 'fail_job', failed)
    with pytest.raises(asyncio.CancelledError):
        await worker.run()
    db.rollback.assert_awaited_once()
    assert db.get.call_args.args[1] == job_id
    assert failed.call_args.args[1] is fresh_job
