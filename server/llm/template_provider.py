"""
Offline template provider: returns the step handler's ready-made A2A envelope instead of an LLM.
Used in demo / test mode and as a fallback when the MCP client gives invalid output repeatedly.
"""

from __future__ import annotations

from typing import Any, Dict

from ..steps.base import StepContext, StepHandler


class TemplateProvider:
    name = "template"

    async def complete(self, ctx: StepContext, handler: StepHandler) -> Dict[str, Any]:
        return handler.template_output(ctx)


template_provider = TemplateProvider()
