"""One way in. Action key -> validated payload -> connector method -> envelope.

Every API route funnels through `dispatch()`. Before this existed each route
repeated the same four steps — resolve the connector, assert the capability,
call the right method, wrap the result — and each one was free to get a detail
subtly wrong.

    dispatch("patient.read", ctx, patient_id="p-1")

What it buys, in order of how often it matters:

  * **A body is validated once, at the edge.** `schemas.registry` maps an
    action to its request schema, so a malformed payload is a 422 with the
    same shape for every EHR — not a vendor 400 discovered after a token
    fetch and a network round trip.
  * **Capability checks cannot be forgotten.** An unsupported action is
    answered from an in-memory set, before any I/O.
  * **The action key is the only thing a route names.** Routes stop knowing
    method names, so renaming a connector method touches ports.py and nothing
    else.

The action -> method map is derived from `OPERATIONS`, never written twice: a
connector method and its action key are already paired there, and inverting
that mapping is how this stays impossible to desynchronise.
"""
import logging
from typing import Any

from pydantic import ValidationError

from app.core import registry
from app.core.ports import OPERATIONS, ConnCtx
from app.errors import InvalidRequest
from app.schemas import get_write_schema

log = logging.getLogger("zbridge.dispatch")

# action key -> connector method name. Inverted from the single table in
# ports.py so the two can never drift.
_METHOD_FOR: dict[str, str] = {action: method for method, action in OPERATIONS.items()}


def method_for(action: str) -> str | None:
    """The connector method that serves an action, or None if unknown."""
    return _METHOD_FOR.get(action)


def known_actions() -> list[str]:
    """Every action the bridge can route, regardless of who implements it."""
    return sorted(_METHOD_FOR)


def validate_body(action: str, body: Any) -> dict:
    """Check a write payload against the action's schema.

    Returns the payload as a plain dict. An action with no registered schema
    passes through untouched — a connector can ship before its schema does.
    """
    payload = body if isinstance(body, dict) else body.model_dump(exclude_unset=True)
    schema = get_write_schema(action)
    if schema is None:
        return payload
    try:
        return schema(**payload).model_dump(exclude_unset=True)
    except ValidationError as e:
        # Pydantic's own error list is the most useful thing we can hand back:
        # it names the field and why it failed, per field.
        raise InvalidRequest(
            f"{action}: the request body is not valid.",
            action=action,
            validation_errors=e.errors(include_url=False),
        ) from e


async def dispatch(action: str, ctx: ConnCtx, /, **kwargs) -> Any:
    """Run one action for one member and return whatever the connector returns.

    Raises `NotSupported` when the EHR has no connector or does not implement
    the action — both answered without touching the network.
    """
    method_name = method_for(action)
    if method_name is None:
        raise InvalidRequest(f"Unknown action {action!r}.",
                             available=known_actions())

    connector = registry.require(ctx.ehr, action)
    log.debug("dispatch action=%s ehr=%s member=%s", action, ctx.ehr, ctx.member_id)
    return await getattr(connector, method_name)(ctx, **kwargs)
