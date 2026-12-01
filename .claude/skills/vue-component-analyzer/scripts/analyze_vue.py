#!/usr/bin/env python3
"""Collect structural facts about Vue single-file components.

Usage: analyze_vue.py <src-dir> [--focus path/to/Component.vue]

Regex based and dependency free, so results are leads to verify, not verdicts.
"""

import argparse
import re
import sys
from collections import defaultdict
from pathlib import Path

LARGE_FILE_LINES = 400
SKIP_DIRS = {"node_modules", "dist"}


def line_of(text, pos):
    return text.count("\n", 0, pos) + 1


def block(text, tag):
    """Return (content, offset) of top-level <tag> blocks, joined if several."""
    # Anchored at column 0 so nested <template v-if> does not end the match early.
    found = list(re.finditer(rf"^<{tag}\b[^>]*>(.*?)^</{tag}>", text, re.S | re.M))
    if not found:
        return "", 0
    start, end = found[0].start(1), found[-1].end(1)
    return text[start:end], start


def braced_body(text, open_pos):
    """Return text from the brace at open_pos to its match (ignores braces in strings)."""
    depth = 0
    for i in range(open_pos, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[open_pos : i + 1]
    return text[open_pos:]


def normalize(code):
    # Strip comments and whitespace so formatting differences don't hide copies.
    code = re.sub(r"/\*.*?\*/|(?<!:)//[^\n]*", "", code, flags=re.S)
    return re.sub(r"\s+", "", code)


FUNC_RE = re.compile(
    r"(?:const\s+(\w+)\s*=\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*=>\s*\{"
    r"|(?:async\s+)?function\s+(\w+)\s*\([^)]*\)\s*\{)"
)
CSS_RULE_RE = re.compile(r"([^{}]+)\{([^{}]*)\}")


def functions(text):
    for m in FUNC_RE.finditer(text):
        yield m.group(1) or m.group(2), line_of(text, m.start()), normalize(
            braced_body(text, m.end() - 1)
        )


def template_findings(template, offset_line, local_funcs):
    out = []
    # Opening tags, allowing ">" inside quoted attribute values.
    for m in re.finditer(r"<[\w-]+(?:\s+(?:\"[^\"]*\"|'[^']*'|[^<>\"'])*)?>", template):
        tag, line = m.group(0), offset_line + line_of(template, m.start()) - 1
        vfor = re.search(r'v-for="\s*\(?([^)"]*?)\)?\s+(?:in|of)\s', tag)
        if not vfor:
            continue
        names = [n.strip() for n in vfor.group(1).split(",")]
        key = re.search(r'(?<![\w-])(?::|v-bind:)key="([^"]*)"', tag)
        if not key:
            # <template v-for> may legally put the key on its child.
            if not tag.startswith("<template"):
                out.append((line, "v-for without :key"))
        elif len(names) > 1 and key.group(1).strip() == names[-1]:
            out.append((line, f"v-for keyed by index ({names[-1]})"))
        if re.search(r"\sv-if=", tag):
            out.append((line, "v-if and v-for on the same element"))

    # Functions called while rendering run again on every re-render. Event
    # handlers (@click etc.) are excluded because they only run on the event.
    rendering = re.sub(r'(?:@|v-on:)[\w.:-]+="[^"]*"', "", template)
    calls = defaultdict(int)
    for expr in re.findall(r'\{\{(.*?)\}\}|(?::|v-)[\w.:-]+="([^"]*)"', rendering, re.S):
        for name in re.findall(r"(?<![.\w])(\w+)\(", "".join(expr)):
            if name in local_funcs:
                calls[name] += 1
    return out, dict(calls)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src", type=Path)
    ap.add_argument("--focus", help="only detail this component (duplicates still compare all)")
    args = ap.parse_args()
    if not args.src.is_dir():
        sys.exit(f"Not a directory: {args.src}")

    files = sorted(
        p
        for p in args.src.rglob("*")
        if p.suffix in {".vue", ".js", ".ts"} and not SKIP_DIRS & set(p.parts)
    )
    sources = {p: p.read_text(encoding="utf-8", errors="replace") for p in files}
    vue = [p for p in files if p.suffix == ".vue"]
    if not vue:
        sys.exit(f"No .vue files under {args.src}")

    funcs = defaultdict(list)  # name -> [(file, line, body)]
    css = defaultdict(set)  # (selector, declarations) -> files
    importers = defaultdict(set)  # component stem -> files importing it
    rows, details = [], []

    for path, text in sources.items():
        rel = path.relative_to(args.src).as_posix()
        # Matches static imports and lazy route imports: import('./Foo.vue').
        for m in re.finditer(r"""(?:from\s+|import\s*\(\s*)['"][^'"]*?([\w-]+)\.vue['"]""", text):
            importers[m.group(1)].add(rel)
        for name, line, body in functions(text):
            funcs[name].append((rel, line, body))

    for path in vue:
        text, rel = sources[path], path.relative_to(args.src).as_posix()
        template, t_off = block(text, "template")
        script, s_off = block(text, "script")
        style, _ = block(text, "style")

        for sel, body in CSS_RULE_RE.findall(re.sub(r"/\*.*?\*/", "", style, flags=re.S)):
            decls = ";".join(sorted(filter(None, (normalize(d) for d in body.split(";")))))
            if decls:
                css[(" ".join(sel.split()), decls)].add(rel)

        if re.search(r"<script[^>]*\ssetup", text):
            api = "script setup"
        elif re.search(r"\bsetup\s*\(", script):
            api = "setup()"
        else:
            api = "options" if script else "none"

        counts = [len(b.strip().splitlines()) for b in (template, script, style)]
        used_by = sorted(importers.get(path.stem, []))
        total = len(text.splitlines())
        rows.append((total, rel, counts, api, len(used_by)))

        if args.focus and not path.as_posix().endswith(args.focus):
            continue
        found, calls = template_findings(
            template, line_of(text, t_off), {n for n, _, _ in functions(script)}
        )
        # A PascalCase tag that is never imported fails to resolve at runtime unless it
        # is registered globally. Vue's built-ins need no import.
        builtins = {"Transition", "TransitionGroup", "KeepAlive", "Teleport", "Suspense",
                    "RouterLink", "RouterView"}
        for m in re.finditer(r"<([A-Z]\w+)", template):
            tag = m.group(1)
            if tag not in builtins and not re.search(rf"\bimport\b[^\n]*\b{tag}\b", script):
                msg = f"<{tag}> used but not imported"
                if not any(existing == msg for _, existing in found):
                    found.append((line_of(text, t_off + m.start()), msg))
        for m in re.finditer(r"\bdeep\s*:\s*true", script):
            found.append((line_of(text, s_off + m.start()), "deep watcher"))
        notes = [f"  - line {line}: {msg}" for line, msg in sorted(found)]
        if calls:
            listed = ", ".join(f"{n} x{c}" for n, c in sorted(calls.items()))
            notes.append(f"  - functions called during render (call sites): {listed}")
        if total > LARGE_FILE_LINES:
            notes.append(f"  - large file ({total} lines)")
        if not used_by and path.stem != "App":
            notes.append("  - no .vue import found (unused, or registered globally)")
        if notes:
            details.append("\n".join([f"- {rel}"] + notes))

    print("## Components (largest first)\n")
    print("| file | lines | template/script/style | API | imported by |")
    print("|---|---|---|---|---|")
    for total, rel, (t, s, c), api, n in sorted(rows, reverse=True):
        print(f"| {rel} | {total} | {t}/{s}/{c} | {api} | {n} |")

    print("\n## Per-file leads\n")
    print("\n".join(details) or "None.")

    print("\n## Functions defined in more than one file\n")
    dupes = 0
    for name, hits in sorted(funcs.items()):
        if len({f for f, _, _ in hits}) < 2:
            continue
        dupes += 1
        variants = len({b for _, _, b in hits})
        same = "identical" if variants == 1 else f"{variants} different bodies"
        where = ", ".join(f"{f}:{line}" for f, line, _ in hits)
        print(f"- `{name}` ({same}): {where}")
    if not dupes:
        print("None.")

    print("\n## CSS rules repeated with identical declarations (3+ files)\n")
    repeated = sorted(
        ((len(f), sel, sorted(f)) for (sel, _), f in css.items() if len(f) >= 3), reverse=True
    )
    for n, sel, where in repeated[:40]:
        print(f"- `{sel}` in {n} files: {', '.join(where)}")
    if len(repeated) > 40:
        print(f"- ... {len(repeated) - 40} more not shown")
    if not repeated:
        print("None.")


if __name__ == "__main__":
    main()
