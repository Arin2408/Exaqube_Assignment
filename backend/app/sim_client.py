"""WebSocket client for the simulator: connect, read, send, reconnect with resume."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Callable

import orjson
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidURI

log = logging.getLogger("sim_client")


class SimClient:
    def __init__(self, url: str, on_frame: Callable[[dict, int], None],
                 on_connected: Callable[[bool], None], on_disconnected: Callable[[], None],
                 resume_from: Callable[[], int | None], finished: Callable[[], bool]) -> None:
        self.url = url
        self.on_frame = on_frame
        self.on_connected = on_connected
        self.on_disconnected = on_disconnected
        self.resume_from = resume_from
        self.finished = finished
        self.out: asyncio.Queue[bytes] | None = None
        self.ws = None
        self._force = asyncio.Event()
        self.ever_connected = False
        self._quiet = False  # said once that nothing is listening; don't repeat every 2 s

    def send_nowait(self, cmd: dict) -> bool:
        """Queue a command for the single writer task. False if we are not connected."""
        if self.ws is None or self.out is None:
            return False
        self.out.put_nowait(orjson.dumps(cmd))
        return True

    def force_reconnect(self) -> None:
        self._force.set()

    async def run(self) -> None:
        backoff = 0.1
        while not self.finished():
            resume = self.resume_from()
            url = self.url if resume is None else f"{self.url}?resume_from={resume}"
            try:
                async with connect(url, max_size=None, ping_interval=20,
                                   open_timeout=5) as ws:
                    log.info("connected: %s", url)
                    self.ever_connected, self._quiet = True, False
                    backoff = 0.1
                    self.ws, self.out = ws, asyncio.Queue()
                    self._force.clear()
                    self.on_connected(resume is not None)
                    writer = asyncio.create_task(self._writer(ws, self.out))
                    watcher = asyncio.create_task(self._watch_force(ws))
                    try:
                        async for raw in ws:
                            recv_ns = time.perf_counter_ns()  # before parsing
                            try:
                                msg = orjson.loads(raw)
                            except orjson.JSONDecodeError:
                                log.error("bad frame: %r", raw[:200])
                                continue
                            if isinstance(msg, dict):
                                try:
                                    self.on_frame(msg, recv_ns)
                                except Exception:  # never let one bad event kill the client
                                    log.exception("error handling %s", msg.get("type"))
                    finally:
                        writer.cancel()
                        watcher.cancel()
            except (OSError, ConnectionClosed, InvalidHandshake, InvalidURI, TimeoutError) as e:
                if self.finished():
                    pass
                elif not self.ever_connected and isinstance(e, OSError):
                    if not self._quiet:
                        self._quiet = True
                        log.info("no simulator at %s yet; waiting for one (or click "
                                 "\"New run\" in the console to start one)", self.url)
                else:
                    log.warning("simulator connection: %s", e)
            finally:
                if self.ws is not None:
                    self.ws, self.out = None, None
                    self.on_disconnected()
            if self.finished():
                break
            await asyncio.sleep(backoff)
            backoff = min(2.0, backoff * 2)
        log.info("simulator client finished")

    async def _writer(self, ws, q: asyncio.Queue) -> None:
        try:
            while True:
                await ws.send((await q.get()).decode())
        except (ConnectionClosed, asyncio.CancelledError):
            pass

    async def _watch_force(self, ws) -> None:
        await self._force.wait()
        log.warning("forcing a reconnect (an event seems lost)")
        await ws.close()
