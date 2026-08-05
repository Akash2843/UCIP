"""
MCAP v2
runner/__init__.py — Public surface of the runner package.
"""
from runner.browser_manager import BrowserManager
from runner.execution_engine import ExecutionEngine, VariantResult
from runner.test_runner import TestRunner
from runner.parallel_runner import ParallelRunner

__all__ = [
    "BrowserManager",
    "ExecutionEngine",
    "VariantResult",
    "TestRunner",
    "ParallelRunner",
]
