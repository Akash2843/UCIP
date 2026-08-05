from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Optional

from playwright.sync_api import Page
from utils.logger import AutoLogger


class Status(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    SKIP = "SKIP"
    ERROR = "ERROR"


@dataclass
class CheckResult:
    name: str
    status: Status
    expected: Any = None
    actual: Any = None
    reason: str = ""
    duration_ms: int = 0
    extra: Dict[str, Any] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return self.status == Status.PASS

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status.value,
            "expected": str(self.expected) if self.expected is not None else None,
            "actual": str(self.actual) if self.actual is not None else None,
            "reason": self.reason,
            "duration_ms": self.duration_ms,
            **self.extra,
        }


class BaseValidator:
    """Base validator. All validators extend this."""

    def __init__(self, driver: Page, logger: AutoLogger) -> None:
        self._driver = driver
        self._logger = logger

    def js(self, script: str) -> Any:
        try:
            return self._driver.evaluate(f"() => {{ {script} }}")
        except Exception as exc:
            self._logger.warning(f"JS execution error: {exc}")
            return None

    def _pass(self, name: str, **kwargs) -> CheckResult:
        self._logger.pass_(name)
        return CheckResult(name=name, status=Status.PASS, **kwargs)

    def _fail(self, name: str, reason: str = "", **kwargs) -> CheckResult:
        self._logger.fail(name, reason)
        return CheckResult(name=name, status=Status.FAIL, reason=reason, **kwargs)

    def _skip(self, name: str, reason: str = "") -> CheckResult:
        self._logger.info(f"SKIP | {name} | {reason}")
        return CheckResult(name=name, status=Status.SKIP, reason=reason)

    def _error(self, name: str, exc: Exception) -> CheckResult:
        self._logger.error(f"ERROR | {name} | {exc}")
        return CheckResult(name=name, status=Status.ERROR, reason=str(exc))
