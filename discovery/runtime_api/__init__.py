"""
discovery/runtime_api — the Runtime API Engine (Phase 3).

Universal detection, inventory, and validation of in-page configurator
APIs. Nothing in this package assumes a vendor, a global name, or a
method list: detection is a vehicle-vocabulary heuristic over whatever
globals the page actually exposes, and validation is generated from the
enumerated inventory of the object that was found.
"""
from discovery.runtime_api import detector, test_generator  # noqa: F401
