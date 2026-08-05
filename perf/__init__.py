"""
perf — UCIP Performance Monitor (Version 1 foundation).

Fully separate from the Validation stack (engines.functional_outcome,
plugins.validators, engines.verification / VerificationEngine, runner.
execution_engine.ExecutionEngine). Performance Monitor never imports that
stack and never assigns PASS/FAIL/WARNING/SKIP — it is observational only.
"""
