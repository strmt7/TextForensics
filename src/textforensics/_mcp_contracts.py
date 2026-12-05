"""Typed adapters for the optional MCP transport.

Import this module only while constructing the MCP server so the core
package does not require Pydantic. Tool annotations are declared in this
module's scope for the SDK's schema generation.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from pydantic import Field


def localization_tool(handler: Callable[[str, int], str]) -> Callable[..., str]:
    """Adapt a localization handler to the strict MCP input contract.

    Args:
        handler: Function accepting checked-by-caller text and integer
            sentences per segment, producing a serialized result.

    Returns:
        The named MCP tool with a positive integer grouping argument.
    """

    def localize_text_patterns(
        text: str,
        sentences_per_segment: Annotated[int, Field(strict=True, ge=1)] = 4,
    ) -> str:
        """Localize diagnostic baseline patterns; not sentence-level authorship."""
        return handler(text, sentences_per_segment)

    return localize_text_patterns
