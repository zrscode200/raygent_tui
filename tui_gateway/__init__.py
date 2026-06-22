"""Raygent TUI gateway: a thin Python bridge between the Ink UI and Raygent.

The gateway speaks newline-delimited JSON-RPC 2.0 over stdio to the Ink
(`ui-tui`) front end, attaches Raygent SDK sessions for the core chat shell,
and forwards callback messages as typed events. Richer reasoning, tool, and
kernel-event streaming is layered on this boundary in later RTUIH groups.
"""

__all__ = ["__version__"]

__version__ = "0.0.0"
