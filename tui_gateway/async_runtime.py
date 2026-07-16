"""Persistent asyncio runtime for session-owned Raygent operations."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Awaitable
from concurrent.futures import Future
from typing import TypeVar

_T = TypeVar("_T")


class GatewayAsyncRuntime:
    """Run gateway coroutines on one durable background event loop."""

    def __init__(self, *, thread_name: str = "raygent-gateway-async") -> None:
        self._thread_name = thread_name
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._closed = False

    def submit(self, awaitable: Awaitable[_T]) -> Future[_T]:
        """Schedule one awaitable on the persistent loop."""

        loop = self._ensure_started()
        return asyncio.run_coroutine_threadsafe(_await_value(awaitable), loop)

    def run(self, awaitable: Awaitable[_T]) -> _T:
        """Run one awaitable synchronously without replacing its event loop."""

        if threading.get_ident() == self._thread_id:
            raise RuntimeError("cannot block the gateway async runtime thread")
        return self.submit(awaitable).result()

    def close(self) -> None:
        """Stop the runtime after callers have closed session-owned work."""

        with self._lock:
            if self._closed:
                return
            self._closed = True
            loop = self._loop
            thread = self._thread
        if loop is not None:
            try:
                loop.call_soon_threadsafe(loop.stop)
            except RuntimeError:
                pass
        if thread is not None and thread.ident != threading.get_ident():
            thread.join(timeout=5)

    def _ensure_started(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._closed:
                raise RuntimeError("gateway async runtime is closed")
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._run_loop,
                    name=self._thread_name,
                    daemon=True,
                )
                self._thread.start()
        self._ready.wait()
        loop = self._loop
        if loop is None or loop.is_closed():
            raise RuntimeError("gateway async runtime failed to start")
        return loop

    def _run_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        with self._lock:
            self._loop = loop
            self._thread_id = threading.get_ident()
            closed = self._closed
            self._ready.set()
        try:
            if not closed:
                loop.run_forever()
        finally:
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(
                    asyncio.gather(*pending, return_exceptions=True)
                )
            loop.run_until_complete(loop.shutdown_asyncgens())
            loop.close()


async def _await_value(awaitable: Awaitable[_T]) -> _T:
    return await awaitable


gateway_async_runtime = GatewayAsyncRuntime()


__all__ = ["GatewayAsyncRuntime", "gateway_async_runtime"]
