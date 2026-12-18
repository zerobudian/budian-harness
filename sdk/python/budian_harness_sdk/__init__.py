"""Thin Python SDK for ``budian-harness exec``.

The SDK deliberately consumes only the public JSONL stdout and exit code of
the exec CLI; it never reads the internal event database.  Interactive
approval is *not* a second bidirectional protocol here: exec reports
``needs_approval`` / ``needs_input`` and stops.  Interactive approval remains
supported only by ACP (and the HTTP UI).
"""

from .client import (
    EXIT_CANCELLED,
    EXIT_CONFIG,
    EXIT_LIMIT,
    EXIT_NEEDS,
    EXIT_OK,
    EXIT_RUN_FAILED,
    EXIT_TIMEOUT,
    KNOWN_EVENT_TYPES,
    SCHEMA_VERSION,
    Client,
    ExecError,
    NeedsApprovalError,
    NeedsInputError,
    RunResult,
    Thread,
    WorkspaceMismatchError,
)

__all__ = [
    "EXIT_CANCELLED",
    "EXIT_CONFIG",
    "EXIT_LIMIT",
    "EXIT_NEEDS",
    "EXIT_OK",
    "EXIT_RUN_FAILED",
    "EXIT_TIMEOUT",
    "KNOWN_EVENT_TYPES",
    "SCHEMA_VERSION",
    "Client",
    "ExecError",
    "NeedsApprovalError",
    "NeedsInputError",
    "RunResult",
    "Thread",
    "WorkspaceMismatchError",
]

