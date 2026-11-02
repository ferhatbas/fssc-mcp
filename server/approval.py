"""
Token-based Approval Gate (ApprovalGate).

For human-in-the-loop step approval, instead of a single global `asyncio.Event`, each waiting
step is given a unique token and its own `asyncio.Future`. This way:
- Two parallel runs cannot steal each other's approval.
- The wait can be time-limited (timeout → returns None, no decision has been made).
- The MCP client can wait on the same token with short polls; even if the wait
  times out the Future stays in place and can be waited on again at the next poll.
"""

import asyncio
import os
import uuid
from typing import Any, Dict, List, Optional

DEFAULT_STEP_APPROVAL_TIMEOUT_S = float(os.environ.get("STEP_APPROVAL_TIMEOUT_S", "1800"))


class ApprovalGate:
    def __init__(self) -> None:
        self._futures: Dict[str, "asyncio.Future[str]"] = {}
        self._infos: Dict[str, Dict[str, Any]] = {}

    # ------------------------------------------------------------------
    # Token lifecycle
    # ------------------------------------------------------------------
    @staticmethod
    def mint() -> str:
        """Generates a new unique approval token."""
        return uuid.uuid4().hex

    def register(self, token: str, info: Optional[Dict[str, Any]] = None) -> "asyncio.Future[str]":
        """Registers a waiting Future for the token (idempotent)."""
        fut = self._futures.get(token)
        if fut is None or fut.done():
            loop = asyncio.get_running_loop()
            fut = loop.create_future()
            self._futures[token] = fut
        if info is not None:
            self._infos[token] = info
        return fut

    def is_pending(self, token: Optional[str]) -> bool:
        fut = self._futures.get(token or "")
        return fut is not None and not fut.done()

    def info(self, token: str) -> Optional[Dict[str, Any]]:
        return self._infos.get(token)

    @property
    def pending_tokens(self) -> List[str]:
        return [t for t, f in self._futures.items() if not f.done()]

    # ------------------------------------------------------------------
    # Waiting and resolution
    # ------------------------------------------------------------------
    async def wait(self, token: str, timeout: Optional[float] = None) -> Optional[str]:
        """
                Waits until the token is resolved and returns the decision.
                Returns None on timeout; the Future stays in place (can be waited on again).
                """
        fut = self.register(token)
        try:
            if timeout is None:
                return await asyncio.shield(fut)
            return await asyncio.wait_for(asyncio.shield(fut), timeout=timeout)
        except asyncio.TimeoutError:
            return None

    def peek(self, token: str) -> Optional[str]:
        """Non-blocking: returns the decision if one was made, otherwise None."""
        fut = self._futures.get(token)
        if fut is not None and fut.done() and not fut.cancelled():
            return fut.result()
        return None

    def resolve(self, token: Optional[str], decision: str) -> bool:
        """Resolves the token with the given decision. Returns False if nothing is waiting."""
        if not token:
            return False
        fut = self._futures.get(token)
        if fut is None or fut.done():
            return False
        fut.set_result(decision)
        return True

    def resolve_all(self, decision: str) -> int:
        """Resolves all waiting tokens with the same decision (e.g. reset → CANCELLED)."""
        count = 0
        for token in list(self._futures.keys()):
            if self.resolve(token, decision):
                count += 1
        return count

    def cancel(self, token: str) -> None:
        """Removes the token from the waiting list (cleanup after timeout)."""
        fut = self._futures.pop(token, None)
        self._infos.pop(token, None)
        if fut is not None and not fut.done():
            fut.cancel()

    def forget(self, token: str) -> None:
        """Deletes the resolved token from memory."""
        self._futures.pop(token, None)
        self._infos.pop(token, None)
