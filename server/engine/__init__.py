"""Pipeline execution engines: the in-process template engine and the MCP client (Claude Desktop / Antigravity) pull engine.

Imports are lazy: the light stdio proxy (`server.stdio_proxy`) only wants `engine.proxy`/`engine.errors`;
so that the template engine and the run API's heavy dependencies (hub, pipeline) do not slow its startup.
"""

__all__ = ["TemplateEngine", "McpClientEngine", "LocalRunsApi"]


def __getattr__(name):
    if name == "TemplateEngine":
        from .template import TemplateEngine
        return TemplateEngine
    if name == "McpClientEngine":
        from .mcp_client import McpClientEngine
        return McpClientEngine
    if name == "LocalRunsApi":
        from .api import LocalRunsApi
        return LocalRunsApi
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
