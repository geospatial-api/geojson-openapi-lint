"""The rule set.

Importing this package registers every rule. Rules are grouped by what they
inspect, but the ids are a single flat, stable namespace.
"""

from __future__ import annotations

from . import collections as _collections  # noqa: F401  (imported for side effects)
from . import document as _document  # noqa: F401
from . import geometry as _geometry  # noqa: F401
from . import operations as _operations  # noqa: F401
from ._registry import REGISTRY, all_rules, emit, get_rule, rule, rule_ids

__all__ = ["REGISTRY", "all_rules", "emit", "get_rule", "rule", "rule_ids"]
