"""A base model that leaves chosen fields out of its dumps while they hold a
given value.

Slot-only additions to stored or golden-dumped shapes (and ``RuleSet``'s
``game`` and ``slot_str_modifier``) must not appear while they sit at their
default, so a dump is byte-identical to what it was before the field existed and
an older build, whose models forbid extra keys, can still read it.

A full dump (``full_dump``, below) keeps every field, at any depth. Use it
where a dump is merged over another (a preset over the rule form) or compared
key by key (campaign rule overrides): there a left-out key reads as "no
change". Never store a full dump.

A wrap serializer rather than ``Field(exclude_if=...)``: an older Pydantic 2.x
ignores ``exclude_if`` (commit c35e57d), which would put the keys back and break
the goldens. The serializer drops the keys on every Pydantic 2.x.

Take a full dump with ``full_dump(model, **dump_kwargs)``. It flips a
ContextVar the serializer reads, so it works on every Pydantic 2.x;
``model_dump(context=FULL_DUMP)`` does the same on Pydantic 2.7 and later.
"""
from __future__ import annotations

from contextvars import ContextVar
from typing import Any, ClassVar

from pydantic import BaseModel, SerializationInfo, SerializerFunctionWrapHandler, model_serializer

# The serialization context that keeps every field (``model_dump(context=FULL_DUMP)``).
FULL_DUMP: dict[str, Any] = {"full": True}

_FULL: ContextVar[bool] = ContextVar("omit_when_full_dump", default=False)


def full_dump(model: BaseModel, **dump_kwargs: Any) -> dict[str, Any]:
    """``model.model_dump(**dump_kwargs)`` keeping every field, at any depth."""
    token = _FULL.set(True)
    try:
        return model.model_dump(**dump_kwargs)
    finally:
        _FULL.reset(token)


class OmitWhen(BaseModel):
    omit_when: ClassVar[dict[str, Any]] = {}

    # No return annotation: an annotated one would replace the model's
    # serialization JSON schema with a bare object.
    @model_serializer(mode="wrap")
    def _omit_defaults(self, handler: SerializerFunctionWrapHandler, info: SerializationInfo):
        data = handler(self)
        context = getattr(info, "context", None)
        if _FULL.get() or (isinstance(context, dict) and context.get("full")):
            return data
        if isinstance(data, dict):
            for key, value in self.omit_when.items():
                if key in data and data[key] == value:
                    del data[key]
        return data
