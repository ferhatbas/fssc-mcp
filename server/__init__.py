"""
Server package initialization.

`app`, `mcp`, `hub` and `TelemetryHub` are imported lazily: when started with `python -m server.main`, the package importing
`server.main` early caused the module to run twice (two FastAPI/MCP instances, RuntimeWarning);
loading the hub early also delayed the startup of the light stdio proxy (`server.stdio_proxy`) by ~6 s.
"""

__all__ = ["TelemetryHub", "hub", "app", "mcp"]


def __getattr__(name):
    if name in ("app", "mcp"):
        from . import main as _main
        return getattr(_main, name)
    if name in ("TelemetryHub", "hub"):
        from . import telemetry as _telemetry
        return getattr(_telemetry, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
