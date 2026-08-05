"""
diagnostics/capture/dom_capture.py — full page source (capped) plus a
lightweight structural summary. Generic Playwright `content()` — no
selector or manufacturer assumptions.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict


def capture(driver: Any, out_dir: Path, event: Any, max_bytes: int = 2_000_000) -> Dict[str, Any]:
    source = driver.content() or ""
    truncated = False
    if len(source.encode("utf-8", errors="ignore")) > max_bytes:
        source = source[: max_bytes // 2]  # rough char-based cap, good enough for forensics
        truncated = True

    out_path = out_dir / "dom.html"
    out_path.write_text(source, encoding="utf-8")

    summary = driver.evaluate(
        """
        () => {
        function summarize(node, depth) {
            if (!node || depth > 6) return null;
            const kids = [];
            for (const child of node.children || []) {
                const s = summarize(child, depth + 1);
                if (s) kids.push(s);
            }
            return {
                tag: node.tagName ? node.tagName.toLowerCase() : null,
                id: node.id || undefined,
                cls: (node.className && typeof node.className === 'string') ? node.className : undefined,
                children: kids.length ? kids : undefined
            };
        }
        return summarize(document.body, 0);
        }
        """
    )

    return {
        "file": out_path.name,
        "truncated": truncated,
        "byte_length": len(source.encode("utf-8", errors="ignore")),
        "structural_summary": summary,
    }
