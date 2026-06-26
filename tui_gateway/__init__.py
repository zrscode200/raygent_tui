"""Raygent TUI gateway: a thin Python bridge between the Ink UI and Raygent.

The gateway speaks newline-delimited JSON-RPC 2.0 over stdio to the Ink
(`ui-tui`) front end, attaches Raygent SDK sessions for the core chat shell,
and forwards public callback messages plus metadata-only kernel activity as
typed events. Raygent's opt-in display-safe SDK stream surface is forwarded as
bounded assistant text deltas, reasoning availability, and tool lifecycle
events; hidden reasoning content remains gated upstream.
"""

__all__ = ["__version__"]

__version__ = "0.0.0"
