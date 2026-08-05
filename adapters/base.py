
"""
adapters/base.py — the Configurator Adapter Layer contract (Adapter SDK).

Separates the universal discovery engine (discovery/) from website-specific
conventions. An adapter knows how to find variants on ONE known type of
configurator (e.g. the MSIL/NEXA convention); the engine
(discovery/variant_discovery.py) tries every registered adapter in order
before falling back to the fully generic DOM-heuristic path
(discovery/generic_variant_scanner.py + generic_variant_page.py) — the
engine itself never needs to know which manufacturers exist. Adding
support for a new manufacturer/configurator convention means adding one
new adapter module, never touching engine code.

Phase 2 contract inversion:
  * VariantPicker is the minimal universal protocol every picker
    implements — list_options / select / reset plus DECLARED capabilities.
    Optional concepts (a compare tray, a customise tab) are capabilities an
    adapter declares, never mandatory methods a generic picker must fake.
  * sniff(ctx) is a bounded, cheap match gate (a couple of fast DOM
    queries, ≤ ~2 s total) answered BEFORE any page-object timeout is
    spent — an adapter whose convention isn't on the page costs
    milliseconds, not its slowest wait. Adapter cost no longer scales
    with the number of registered adapters.
  * ready_hint is an optional CSS selector the launch sequence may probe
    briefly to SHORTEN readiness detection on a matching site. It can
    never lengthen the generic path — an absent hint just means the
    generic stable-state wait decides.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import FrozenSet, List, Optional, Tuple


class SniffContext:
    """Cheap, read-only page probes for ConfiguratorAdapter.sniff().

    Every method is a single fast query and never raises — a page that
    can't be probed simply doesn't match. Adapters must keep the whole
    sniff within ~2 seconds; one or two css_count() calls is the norm.

    Playwright-native (fixed 2026-08-01): `driver` is a real Playwright
    `Page` in every production caller (variant_discovery.py's own
    `AdapterRegistry.all()` loop) — this class previously called
    Selenium's `find_elements(By.CSS_SELECTOR, ...)`/`.current_url`/
    `.execute_script(...)` against it, which always raised (no such
    methods on a Page) and was silently swallowed by the try/except
    below, so `css_count()` always returned 0 and every adapter's
    `sniff()` always reported "no match" — even on a page that
    genuinely matched. See tests/regression/test_selenium_migration_
    ratchet.py for the migration history; this was the sole remaining
    Selenium call site in the codebase.
    """

    def __init__(self, driver) -> None:
        self._driver = driver

    @property
    def url(self) -> str:
        try:
            return self._driver.url or ""
        except Exception:
            return ""

    @property
    def title(self) -> str:
        try:
            return self._driver.title() or ""
        except Exception:
            return ""

    def css_count(self, css: str) -> int:
        try:
            return len(self._driver.query_selector_all(css))
        except Exception:
            return 0

    def js(self, script: str):
        try:
            return self._driver.evaluate(script)
        except Exception:
            return None


class VariantPicker(ABC):
    """The minimal universal picker protocol.

    The execution engine and plugins drive every picker through exactly
    this surface. Anything beyond it (a panel flow, a compare tray, a
    customise tab) is adapter-private machinery reached only when the
    picker DECLARES the matching capability — so a generic or runtime-API
    picker never has to fake Nexa-shaped no-ops again.
    """

    #: Declared optional capabilities, e.g. frozenset({"compare", "customise"}).
    capabilities: FrozenSet[str] = frozenset()

    #: VerificationResult.to_dict() evidence for how this picker was
    #: verified, when a verification-backed tier produced it.
    verification: Optional[dict] = None

    def supports(self, capability: str) -> bool:
        return capability in self.capabilities

    @abstractmethod
    def list_options(self) -> List[str]:
        """Return the selectable variant/trim display names."""
        raise NotImplementedError

    @abstractmethod
    def select(self, name: str) -> bool:
        """Select the named option; True on success."""
        raise NotImplementedError

    def reset(self) -> None:
        """Return the page to a state where the next select() works.
        Default: nothing to do (pickers whose options stay visible)."""
        return None


class ConfiguratorAdapter(ABC):
    """One known configurator convention."""

    name: str = "adapter"

    #: Optional CSS selector probed briefly at launch to shorten readiness
    #: detection when this adapter's convention is present. Empty = none.
    ready_hint: str = ""

    #: Runtime-API getter names this adapter's own convention has PROVEN,
    #: via direct live measurement (never assumed), can never produce a
    #: comparable value for FOVE/verification evidence — e.g. a getter
    #: whose JSON serialization always throws (a circular reference or an
    #: over-size structure), so every capture would otherwise pay its real
    #: cost only to record a fixed, information-free placeholder. Seeded
    #: into discovery.verification's shared exclusion registry the moment
    #: this adapter's sniff() matches (discovery/variant_discovery.py),
    #: so FOVE never calls them even on the very first capture of a
    #: session. Empty by default for every adapter that doesn't declare
    #: one — the universal engine (discovery/verification.py) never
    #: hardcodes a getter name itself; only an adapter, which is allowed
    #: to hold convention-specific knowledge, may populate this.
    known_unserializable_getters: FrozenSet[str] = frozenset()

    def sniff(self, ctx: SniffContext) -> bool:
        """Cheap bounded gate: does this page look like this adapter's
        convention? Called before discover_variants(); returning False
        skips the adapter entirely, so no page-object timeout is ever
        spent on a non-matching site. Default True preserves the
        try-every-adapter behavior for adapters that don't implement it."""
        return True

    @abstractmethod
    def discover_variants(self, driver, logger) -> Tuple[object, List[str]]:
        """
        Attempt this adapter's known convention against the live page.

        Returns (picker, names). `picker` is reused for the rest of the
        session and must implement the VariantPicker protocol
        (list_options / select / reset / capabilities); adapters wrapping
        legacy page objects should return a wrapper that adds the protocol
        and passes any extra adapter-private methods through.

        An empty `names` list means this adapter's convention wasn't found
        on the current page — not an error — so the caller tries the next
        adapter, then the generic fallback. Only genuinely unexpected
        exceptions should propagate; callers treat those identically to an
        empty result (log and move on).
        """
        raise NotImplementedError
