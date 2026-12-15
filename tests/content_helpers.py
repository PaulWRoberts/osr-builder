"""Test helpers for content selection (``RuleSet.core_content`` and the opt-in
``RuleSet.content_sources``).

A ``RuleSet()`` takes all core content and no other book. Tests that exercise
supplement / Carcass Crawler content switch the books on explicitly.
"""
from aose.models.upgrade import LEGACY_SUPPLEMENT_IDS

# Every non-core source in the bundled data.
ALL_SOURCES = list(LEGACY_SUPPLEMENT_IDS)


def sources_except(*off: str) -> list[str]:
    """Every bundled book except ``off`` (the old "disable one source")."""
    return [s for s in ALL_SOURCES if s not in off]


def every_book(*extra: str) -> list[str]:
    """Every bundled book plus test-only source ids (the old "nothing disabled")."""
    return [*ALL_SOURCES, *extra]
