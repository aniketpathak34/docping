"""Connector auto-discovery.

Walks `app/connectors/`, imports every subpackage, and collects anything
decorated with `@register`.

    mkdir app/connectors/elation  +  @register class Elation(...)  ->  live
    rm -rf app/connectors/elation                                  ->  gone

No central list, no if/elif chain, no edits to shared code. That property is
the point of the whole design: adding the fifteenth EHR is exactly as cheap as
adding the second.
"""
import importlib
import logging
import pkgutil
from pathlib import Path

from app.core.ports import Connector, capabilities_of
from app.errors import NotSupported

log = logging.getLogger("zbridge.registry")

_CONNECTORS: dict[str, Connector] = {}
_CAPS: dict[str, set[str]] = {}


def _identity(cls: type) -> str:
    return f"{cls.__module__}.{cls.__qualname__}"


def register(cls: type[Connector]) -> type[Connector]:
    """Class decorator. Instantiates once — connectors are stateless singletons;
    all per-request state travels in ConnCtx, never on the instance.

    Re-registering the SAME class is a no-op, so importing a connector module
    twice (uvicorn --reload, a test importing it directly, discover() running
    after something already pulled it in) is harmless. Two DIFFERENT classes
    claiming one `ehr` is still a hard error — that is a real conflict.
    """
    if not cls.ehr:
        raise RuntimeError(f"{cls.__name__} must set `ehr`")

    existing = _CONNECTORS.get(cls.ehr)
    if existing is not None:
        if _identity(type(existing)) == _identity(cls):
            return cls  # same connector, re-imported
        raise RuntimeError(
            f"duplicate connector for {cls.ehr!r}: "
            f"{_identity(type(existing))} and {_identity(cls)}"
        )

    _CONNECTORS[cls.ehr] = cls()
    _CAPS[cls.ehr] = capabilities_of(cls)
    return cls


def discover() -> None:
    """Import every connector package. Called once at startup.

    A broken connector is logged and skipped — one bad vendor package must not
    stop the service from serving the other thirteen.
    """
    import app.connectors as pkg

    root = Path(pkg.__file__).parent
    for mod in pkgutil.iter_modules([str(root)]):
        if not mod.ispkg or mod.name.startswith("_"):
            continue
        try:
            importlib.import_module(f"app.connectors.{mod.name}")
        except Exception:
            log.exception("connector %r failed to load — skipping", mod.name)

    log.info(
        "connectors loaded: %s",
        ", ".join(f"{k}({len(v)} ops)" for k, v in sorted(_CAPS.items())) or "none",
    )


def get(ehr: str) -> Connector:
    conn = _CONNECTORS.get(ehr)
    if conn is None:
        raise NotSupported(
            f"No connector for EHR {ehr!r}.", available=sorted(_CONNECTORS),
        )
    return conn


def require(ehr: str, capability: str) -> Connector:
    """Resolve a connector AND assert the capability in one step.

    An unsupported operation is answered from an in-memory set — no vendor
    call, no token fetch, no database query, ~microseconds.
    """
    conn = get(ehr)
    if capability not in _CAPS[ehr]:
        raise NotSupported(
            f"{ehr} does not support {capability}.",
            ehr=ehr, capability=capability, supported=sorted(_CAPS[ehr]),
        )
    return conn


def capabilities(ehr: str | None = None) -> dict[str, list[str]]:
    if ehr:
        return {ehr: sorted(_CAPS.get(ehr, set()))}
    return {k: sorted(v) for k, v in sorted(_CAPS.items())}


def names() -> list[str]:
    return sorted(_CONNECTORS)


def supports(ehr: str, capability: str) -> bool:
    return capability in _CAPS.get(ehr, set())
