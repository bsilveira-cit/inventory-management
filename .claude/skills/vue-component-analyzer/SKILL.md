---
name: vue-component-analyzer
description: Analyze Vue component structure and recommend optimizations for performance and code reuse. Use whenever the user asks to analyze, audit or review the structure of Vue components or views; asks why a page is slow or re-rendering too much; or mentions duplicated logic or styles, oversized components, extracting composables or shared components, or cleaning up the frontend, even if they don't say "analyze". Not for building new features or for backend code.
---

# Vue Component Analyzer

Find the structural changes that would most improve performance and reuse, explain them with evidence, and let the user choose what to apply. A short list of verified, worthwhile findings beats a long list of generic advice.

## 1. Collect facts

From the repository root:

```bash
python3 .claude/skills/vue-component-analyzer/scripts/analyze_vue.py client/src
```

Add `--focus views/Orders.vue` when the user asks about one component. Duplicates are still compared across the whole tree, which is what shows whether something in that file already exists elsewhere.

The output lists component sizes, import counts, template leads, repeated functions and repeated CSS rules.

## 2. Verify by reading

The script matches text, so treat each line as a lead. Read the code behind anything you intend to report. Also read `utils/`, `composables/` and `api.js`, because the right fix is often to use something that already exists.

Judge each kind of lead:

- **Repeated functions.** "Different bodies" may be drift (a bug waiting to happen) or intentionally different behavior. Compare them and say which. Merging functions that format differently changes what users see, so name that difference. Identical one-line wrappers such as `close` are usually not worth extracting alone, but may disappear as part of a shared component.
- **Repeated CSS and markup.** Several files sharing the same rules usually points to a missing component (for example a base modal with slots), which is better than moving CSS to a global file. Compare the templates too.
- **Functions called during render.** Most are cheap formatters and fine as they are. Report one only when it does real work (filtering, sorting, reducing) or runs inside a large loop, especially when the same call repeats with the same argument. A `computed` is the usual fix.
- **Index keys.** They matter when the list can reorder, filter, insert or delete. For a fixed list, call it a minor cleanup.
- **Large files.** Size alone is not a finding. Name the specific pieces to extract and what each would receive as props and emit.
- **Used but not imported.** Unless registered globally, the component never renders. That is a bug, so report it as one, apart from the optimizations.
- **No import found.** Check the router and global registration before calling a component unused.

The script cannot see these, so look for them while reading:

- Data reloaded or recomputed more often than needed (watchers, filter changes, duplicate API calls)
- Linear lookups (`find`, `filter`, `includes`) inside a loop, where a `Map` or `Set` built once would do
- Sorting or mutating a source array inside a `computed`
- Large non-mutated datasets in deep `ref` where `shallowRef` would do
- Route components or heavy modals imported eagerly that could load lazily
- Event listeners, timers or observers not cleaned up on unmount
- Stateful logic repeated across components that belongs in a composable

Keep recommendations proportionate to the data. Virtual scrolling or memoization for a list of a few dozen rows adds complexity for no gain. Check actual data sizes (here, `server/data/*.json`) and don't claim a speedup you haven't measured; say "avoids repeated work" instead.

## 3. Report

Reply in chat using this structure. Rank by benefit relative to effort and risk, and keep to roughly the top 5-8.

```
## Summary
One or two sentences: overall state and the single most valuable change.

## Findings
### 1. <short title>  [Performance | Reuse]  Impact: high/medium/low  Effort: S/M/L
Where: path:line, path:line
Problem: what happens now and why it matters
Suggestion: the change, with a small code sketch if it helps
Risk: what could behave differently, and how to check it

## Not worth changing
Leads you checked and rejected, one line each.

## Next step
Ask which numbered findings to apply.
```

If you notice an outright bug along the way, mention it separately from the optimizations.

## 4. Apply only what the user approves

Stop after the report. Analysis is a request for advice, so do not edit files until the user picks findings. If they asked for fixes up front, show the findings first and then apply them.

When applying:

- Delegate any creation or significant change of a `.vue` file to the `vue-expert` subagent (a project rule in CLAUDE.md). Give it the finding, file paths and the behavior that must stay the same.
- Apply one finding at a time so each can be reviewed or reverted on its own.
- Comment any non-obvious logic change.
- Run `npm run build` in `client/`, then check the affected pages in the browser with the Playwright tools (`http://localhost:3000`). A build passing does not show that the UI still looks or behaves the same.
