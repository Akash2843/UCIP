"""
diagnostics/function_tracer.py — Button → engine-call tracer.

Verifies the TRANSITION, not just the outcome: when a UI control is
clicked, which runtime-API methods (window.ONE3D.* by default) did the
page actually invoke? Every call is recorded — name, stringified args,
timestamp — into window.__FOVE_CALL_LOG for Python to harvest.

Safety discipline (this is a diagnostic observer; it must be incapable
of changing engine behavior):
  * NEVER a Proxy replacement of the global — the engine holds direct
    references to its own object and calls itself through it
    (ONE3D.playFTF(...) inside its own add flow); swapping identity
    could break the very thing being observed. Each function-valued
    property is wrapped IN PLACE on the same object instead.
  * Record-then-call-through: the wrapper always forwards to the
    original with the original `this` and arguments, returns its value
    unchanged, and swallows any recording failure — a broken log can
    never become a broken engine call.
  * Bounded: the log is capped (oldest dropped, drop-count kept) so a
    method called every animation frame can't grow memory unboundedly.
  * Idempotent install, reversible uninstall (own methods restored,
    prototype methods un-shadowed).
  * Object.prototype builtins are never wrapped — pure noise, real risk.

Every Python function here is safe to call unconditionally: never
raises, degrades to None/False/[] when the page or API isn't there.
"""
from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional

CALL_LOG_GLOBAL = "__FOVE_CALL_LOG"

_INSTALL_JS = r"""
/* __UCIP_TRACER_INSTALL__ */
([globalName, cap]) => {
cap = cap || 500;
const api = window[globalName];
if (!api) return -1;
if (window.__FOVE_TRACER && window.__FOVE_TRACER.target === globalName)
    return window.__FOVE_TRACER.wrapped;   // idempotent
window.__FOVE_CALL_LOG = [];
const tracer = {target: globalName, originals: {}, wrapped: 0, dropped: 0, cap: cap};
const SKIP = new Set(['constructor', 'hasOwnProperty', 'isPrototypeOf',
                      'propertyIsEnumerable', 'toLocaleString', 'toString', 'valueOf',
                      '__defineGetter__', '__defineSetter__',
                      '__lookupGetter__', '__lookupSetter__']);
const seen = new Set();
let cur = api;
while (cur && cur !== Object.prototype && cur !== Function.prototype) {
    let names;
    try { names = Object.getOwnPropertyNames(cur); } catch (e) { break; }
    for (const name of names) {
        if (seen.has(name) || SKIP.has(name)) continue;
        seen.add(name);
        let fn;
        try { fn = api[name]; } catch (e) { continue; }
        if (typeof fn !== 'function') continue;
        const own = Object.prototype.hasOwnProperty.call(api, name);
        try {
            api[name] = (function (methodName, original) {
                return function () {
                    try {
                        const args = [];
                        for (let i = 0; i < arguments.length; i++) {
                            const a = arguments[i];
                            const t = typeof a;
                            let s;
                            if (t === 'function') s = '[function]';
                            else if (t === 'object' && a !== null) {
                                try { s = JSON.stringify(a); } catch (e) { s = '[object]'; }
                                if (typeof s === 'string' && s.length > 200) s = s.slice(0, 200);
                            } else s = String(a);
                            args.push(s);
                        }
                        const log = window.__FOVE_CALL_LOG;
                        if (log.length >= tracer.cap) { log.shift(); tracer.dropped += 1; }
                        log.push({name: methodName, args: args,
                                  t: performance.now(), ts: Date.now()});
                    } catch (e) { /* recording must never break the engine */ }
                    return original.apply(this, arguments);
                };
            })(name, fn);
            tracer.originals[name] = {fn: fn, own: own};
            tracer.wrapped += 1;
        } catch (e) { /* non-writable property — skip, never fatal */ }
    }
    try { cur = Object.getPrototypeOf(cur); } catch (e) { break; }
}
window.__FOVE_TRACER = tracer;
return tracer.wrapped;
}
"""

_CLEAR_JS = r"""
/* __UCIP_TRACER_CLEAR__ */
() => {
window.__FOVE_CALL_LOG = [];
if (window.__FOVE_TRACER) window.__FOVE_TRACER.dropped = 0;
return true;
}
"""

_HARVEST_JS = r"""
/* __UCIP_TRACER_HARVEST__ */
([clearAfter]) => {
const log = window.__FOVE_CALL_LOG || [];
const out = log.slice();
if (clearAfter) window.__FOVE_CALL_LOG = [];
return out;
}
"""

_STATUS_JS = r"""
/* __UCIP_TRACER_STATUS__ */
() => {
const t = window.__FOVE_TRACER;
return {installed: !!t,
        target: t ? t.target : null,
        wrapped: t ? t.wrapped : 0,
        dropped: t ? t.dropped : 0,
        log_len: (window.__FOVE_CALL_LOG || []).length};
}
"""

_UNINSTALL_JS = r"""
/* __UCIP_TRACER_UNINSTALL__ */
() => {
const t = window.__FOVE_TRACER;
if (!t) return false;
const api = window[t.target];
if (api) {
    for (const name of Object.keys(t.originals)) {
        const rec = t.originals[name];
        try {
            if (rec.own) api[name] = rec.fn;
            else delete api[name];   // un-shadow the prototype method
        } catch (e) {}
    }
}
delete window.__FOVE_TRACER;
window.__FOVE_CALL_LOG = [];
return true;
}
"""


def install(driver: Any, global_name: str = "ONE3D", cap: int = 500) -> Optional[int]:
    """Inject the spy. Returns how many methods were wrapped, -1 when the
    global doesn't exist on this page, None when injection itself failed.
    Idempotent — a second call on the same page is a no-op returning the
    original wrapped count."""
    try:
        out = driver.evaluate(_INSTALL_JS, [global_name, cap])
        return int(out) if isinstance(out, (int, float)) else None
    except Exception:
        return None


def clear(driver: Any) -> bool:
    """Reset the call log (call before the action under observation)."""
    try:
        return bool(driver.evaluate(_CLEAR_JS))
    except Exception:
        return False


def harvest(driver: Any, clear_after: bool = False) -> List[Dict[str, Any]]:
    """Read every recorded call, chronological order. Each entry:
    {"name", "args", "t" (performance.now), "ts" (epoch ms)}."""
    try:
        raw = driver.evaluate(_HARVEST_JS, [clear_after])
        return [e for e in raw if isinstance(e, dict)] if isinstance(raw, list) else []
    except Exception:
        return []


def status(driver: Any) -> Dict[str, Any]:
    try:
        raw = driver.evaluate(_STATUS_JS)
        return raw if isinstance(raw, dict) else {"installed": False}
    except Exception:
        return {"installed": False}


def uninstall(driver: Any) -> bool:
    """Restore every original method. True when a tracer was removed."""
    try:
        return bool(driver.evaluate(_UNINSTALL_JS))
    except Exception:
        return False


def trace(driver: Any, action: Callable[[], Any], settle_s: float = 0.0,
          global_name: str = "ONE3D", cap: int = 500) -> List[Dict[str, Any]]:
    """The one-shot flow: ensure installed → clear → run `action` →
    settle → harvest. The action always runs even if the spy could not
    be installed (a diagnostic must never block the caller's real work);
    in that case the harvest is simply empty. An exception raised by
    `action` propagates to the caller — it's their action, and hiding
    its failure behind an empty trace would be a silent miss."""
    install(driver, global_name=global_name, cap=cap)
    clear(driver)
    try:
        action()
    finally:
        if settle_s > 0:
            time.sleep(settle_s)
    return harvest(driver)


def calls_named(calls: List[Dict[str, Any]], name: str) -> List[Dict[str, Any]]:
    """Filter a harvested log to one method's calls."""
    return [c for c in calls or [] if isinstance(c, dict) and c.get("name") == name]


def format_calls(calls: List[Dict[str, Any]], limit: int = 25,
                 width: int = 120) -> List[str]:
    """Compact 'name(arg, arg)' strings for ledger/report attachment —
    bounded in both count and per-entry width so a chatty render loop
    can never bloat a ledger record. Never raises."""
    out: List[str] = []
    try:
        for c in (calls or [])[:max(limit, 0)]:
            if not isinstance(c, dict):
                continue
            args = ", ".join(str(a) for a in (c.get("args") or []))
            out.append(f"{c.get('name', '?')}({args})"[:width])
    except Exception:
        pass
    return out
