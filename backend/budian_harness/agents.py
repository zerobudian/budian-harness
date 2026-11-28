from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Literal

from .ids import new_id

AgentPermission = Literal["read-only", "full"]
AgentStatus = Literal["running", "idle", "completed", "killed"]

ACTIVE_STATUSES = frozenset({"running", "idle"})
TERMINAL_STATUSES = frozenset({"completed", "killed"})


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class AgentLimitError(Exception):
    """Raised when a parent would exceed its concurrent subagent limit."""


class AgentError(Exception):
    """Raised for invalid agent operations such as messaging a finished agent."""


@dataclass
class AgentRecord:
    id: str
    session_id: str
    parent_id: str | None
    name: str
    description: str
    prompt: str
    permission: AgentPermission
    status: AgentStatus
    created_at: str
    ended_at: str | None = None
    inbox: list[dict[str, Any]] = field(default_factory=list)

    def snapshot(self) -> dict[str, Any]:
        """Event-safe view; inbox contents stay available via claim_inbox."""
        return {
            "id": self.id,
            "session_id": self.session_id,
            "parent_id": self.parent_id,
            "name": self.name,
            "description": self.description,
            "prompt": self.prompt,
            "permission": self.permission,
            "status": self.status,
            "created_at": self.created_at,
            "ended_at": self.ended_at,
            "inbox_count": len(self.inbox),
        }


class AgentManager:
    """In-memory coordination for subagents, independent of model execution.

    A parent session may have at most ``max_concurrent`` active subagents
    (running or idle). Names are unique per parent session, including finished
    agents, so a later spawn cannot silently reuse an old identity.

    All public methods are synchronous and guarded by a re-entrant lock, so
    they are safe to call from worker threads or an event loop thread. Callbacks
    (``emit``/``on_wake``) run after state changes and outside the lock, which
    lets them call back into the manager without deadlocking.

    Delivery semantics:

    * running target: message is queued for its next turn;
    * idle target: message is queued, the target becomes running and
      ``on_wake`` is called so the runtime can start a turn;
    * completed/killed target: messaging is rejected.
    """

    def __init__(
        self,
        max_concurrent: int = 8,
        emit: Callable[[str, str, dict[str, Any]], None] | None = None,
        on_wake: Callable[[str, dict[str, Any]], None] | None = None,
    ):
        if max_concurrent < 1:
            raise ValueError("max_concurrent must be at least 1")
        self.max_concurrent = max_concurrent
        self.emit = emit
        self.on_wake = on_wake
        self._agents: dict[str, AgentRecord] = {}
        self._lock = threading.RLock()

    # -- lifecycle --------------------------------------------------------
    def spawn(
        self,
        parent_session_id: str,
        name: str,
        description: str,
        prompt: str,
        permission: AgentPermission = "read-only",
        parent_id: str | None = None,
    ) -> AgentRecord:
        clean_name = name.strip()
        if not clean_name:
            raise AgentError("agent name must not be empty")
        if permission not in ("read-only", "full"):
            raise AgentError(f"unknown agent permission: {permission}")

        with self._lock:
            for agent in self._agents.values():
                if agent.session_id == parent_session_id and agent.name == clean_name:
                    raise AgentError(
                        f"agent name already exists in session {parent_session_id}: {clean_name}"
                    )
            active = sum(
                1
                for agent in self._agents.values()
                if agent.session_id == parent_session_id and agent.status in ACTIVE_STATUSES
            )
            if active >= self.max_concurrent:
                raise AgentLimitError(
                    f"session {parent_session_id} already has {active} active agents "
                    f"(max {self.max_concurrent})"
                )
            record = AgentRecord(
                id=new_id("agt"),
                session_id=parent_session_id,
                parent_id=parent_id,
                name=clean_name,
                description=description,
                prompt=prompt,
                permission=permission,
                status="running",
                created_at=_utc_now(),
            )
            self._agents[record.id] = record

        self._emit(record.session_id, "agent.spawned", {"agent": record.snapshot()})
        return record

    def mark_idle(self, agent_id: str) -> AgentRecord:
        with self._lock:
            record = self._require(agent_id)
            if record.status in TERMINAL_STATUSES:
                raise AgentError(f"agent {agent_id} is already {record.status}")
            if record.status == "idle":
                return record
            record.status = "idle"
        self._emit(record.session_id, "agent.idle", {"agent": record.snapshot()})
        return record

    def mark_completed(self, agent_id: str) -> AgentRecord:
        with self._lock:
            record = self._require(agent_id)
            if record.status == "completed":
                return record
            if record.status == "killed":
                raise AgentError(f"agent {agent_id} was killed")
            record.status = "completed"
            record.ended_at = _utc_now()
        self._emit(record.session_id, "agent.completed", {"agent": record.snapshot()})
        return record

    def kill(self, agent_id: str) -> AgentRecord:
        with self._lock:
            record = self._require(agent_id)
            if record.status == "killed":
                return record
            if record.status == "completed":
                raise AgentError(f"agent {agent_id} is already completed")
            record.status = "killed"
            record.ended_at = _utc_now()
        self._emit(record.session_id, "agent.killed", {"agent": record.snapshot()})
        return record

    # -- messaging --------------------------------------------------------
    def send_message(
        self,
        from_id: str,
        to_id: str,
        message: str,
        kind: str = "message",
    ) -> dict[str, Any]:
        with self._lock:
            target = self._require(to_id)
            if target.status in TERMINAL_STATUSES:
                raise AgentError(f"cannot message {target.status} agent {to_id}")
            item = self._message(from_id, to_id, message, kind)
            target.inbox.append(item)
            if target.status == "running":
                delivery = "queued"
            else:
                target.status = "running"
                delivery = "woken"

        self._emit(target.session_id, "agent.message", {
            "agent_id": target.id,
            "from_id": from_id,
            "to_id": to_id,
            "kind": kind,
            "delivery": delivery,
            "message": item,
        })
        if delivery == "woken":
            self._wake(target.id, item)
        return {"status": delivery, "message": item}

    def broadcast(self, from_id: str, message: str) -> int:
        """Deliver to every active agent in the sender's session except itself.

        An unknown sender (for example the main agent, which is not stored here)
        broadcasts to every active agent. Idle recipients are woken exactly like
        a direct message.
        """
        now = _utc_now()
        wakes: list[tuple[str, dict[str, Any]]] = []
        deliveries: list[dict[str, Any]] = []
        recipients: list[str] = []
        with self._lock:
            sender = self._agents.get(from_id)
            scope = sender.session_id if sender is not None else None
            targets = [
                agent
                for agent in self._agents.values()
                if agent.status in ACTIVE_STATUSES
                and agent.id != from_id
                and (scope is None or agent.session_id == scope)
            ]
            for target in targets:
                item = {
                    "id": new_id("msg"),
                    "from_id": from_id,
                    "to_id": target.id,
                    "message": message,
                    "kind": "broadcast",
                    "created_at": now,
                }
                target.inbox.append(item)
                if target.status == "running":
                    delivery = "queued"
                else:
                    target.status = "running"
                    delivery = "woken"
                    wakes.append((target.id, item))
                recipients.append(target.id)
                deliveries.append({"to_id": target.id, "delivery": delivery, "message_id": item["id"]})
            event_session = (
                sender.session_id
                if sender is not None
                else (targets[0].session_id if targets else "")
            )

        self._emit(event_session, "agent.broadcast", {
            "from_id": from_id,
            "count": len(recipients),
            "recipients": recipients,
            "deliveries": deliveries,
        })
        for agent_id, item in wakes:
            self._wake(agent_id, item)
        return len(recipients)

    def claim_inbox(self, agent_id: str) -> list[dict[str, Any]]:
        with self._lock:
            record = self._require(agent_id)
            claimed = record.inbox
            record.inbox = []
            return claimed

    # -- queries ----------------------------------------------------------
    def list_agents(
        self,
        parent_session_id: str | None = None,
        running_only: bool = False,
    ) -> list[AgentRecord]:
        with self._lock:
            agents = list(self._agents.values())
        if parent_session_id is not None:
            agents = [agent for agent in agents if agent.session_id == parent_session_id]
        if running_only:
            return [agent for agent in agents if agent.status == "running"]
        return [agent for agent in agents if agent.status in ACTIVE_STATUSES]

    def get(self, agent_id: str) -> AgentRecord | None:
        with self._lock:
            return self._agents.get(agent_id)

    # -- internals --------------------------------------------------------
    def _require(self, agent_id: str) -> AgentRecord:
        record = self._agents.get(agent_id)
        if record is None:
            raise AgentError(f"unknown agent: {agent_id}")
        return record

    @staticmethod
    def _message(from_id: str, to_id: str, message: str, kind: str) -> dict[str, Any]:
        return {
            "id": new_id("msg"),
            "from_id": from_id,
            "to_id": to_id,
            "message": message,
            "kind": kind,
            "created_at": _utc_now(),
        }

    def _emit(self, session_id: str, event_type: str, data: dict[str, Any]) -> None:
        if self.emit is not None:
            self.emit(session_id, event_type, data)

    def _wake(self, agent_id: str, message: dict[str, Any]) -> None:
        if self.on_wake is not None:
            self.on_wake(agent_id, message)
