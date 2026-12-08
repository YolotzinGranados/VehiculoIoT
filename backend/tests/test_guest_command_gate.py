import asyncio

import pytest

from app.core.exceptions import ConflictError
from app.services.guest_command_gate import GuestCommandGate


def test_stop_runs_after_current_movement_and_rejects_queued_movements():
    async def scenario():
        gate = GuestCommandGate()
        events = []
        movement_started = asyncio.Event()
        release_movement = asyncio.Event()

        async def current_movement():
            events.append("movement-start")
            movement_started.set()
            await release_movement.wait()
            events.append("movement-sent")
            return "movement"

        async def stop():
            events.append("stop-sent")
            return "stop"

        async def queued_movement():
            events.append("queued-movement-sent")

        active = asyncio.create_task(gate.movement(current_movement))
        await movement_started.wait()
        stop_task = asyncio.create_task(gate.stop(stop))
        queued_task = asyncio.create_task(gate.movement(queued_movement))
        await asyncio.sleep(0)
        assert gate.stop_pending

        with pytest.raises(ConflictError):
            await queued_task

        release_movement.set()
        assert await active == "movement"
        assert await stop_task == "stop"
        assert events == ["movement-start", "movement-sent", "stop-sent"]
        assert not gate.stop_pending

    asyncio.run(scenario())


def test_stop_pending_rejects_new_movements():
    async def scenario():
        gate = GuestCommandGate()
        entered = asyncio.Event()
        release = asyncio.Event()

        async def stop():
            entered.set()
            await release.wait()

        stop_task = asyncio.create_task(gate.stop(stop))
        await entered.wait()

        with pytest.raises(ConflictError):
            await gate.movement(lambda: asyncio.sleep(0))

        release.set()
        await stop_task

    asyncio.run(scenario())
