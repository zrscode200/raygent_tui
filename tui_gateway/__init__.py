"""Raygent TUI gateway: a thin Python bridge between the Ink UI and Raygent.

The gateway speaks newline-delimited JSON-RPC 2.0 over stdio to the Ink
(`ui-tui`) front end, and (from RTUIH-001 on) attaches a Raygent SDK session
and forwards its callback stream as typed events. RTUIH-000 lays down only the
handshake skeleton: no Raygent attach, no event streaming yet.
"""

__all__ = ["__version__"]

__version__ = "0.0.0"
