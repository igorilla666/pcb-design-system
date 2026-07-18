# Manufacturer implementation guidance

Do not synthesize a circuit topology from ratings alone. Before electrical
freeze, inspect official manufacturer material for every schematic component:

- datasheet typical/recommended applications;
- reference designs and evaluation modules;
- application notes and design procedures;
- layout, grounding, thermal, startup and shutdown guidance.

Record the result in `docs/manufacturer-guidance.json`. The component inventory
must exactly match `docs/schematic-source.json`. Every search cites controlled
source IDs already present in the electrical freeze and covers all four search
classes, even when the manufacturer publishes no applicable guidance.
Each record keeps the schematic `component_value` separate from the exact
manufacturer and MPN used for the official search.

The `search.reference_design` object must say `found` or `not_found`, list the
manufacturer locations checked and, when found, cite controlled source IDs.
`not_found` is a mandatory human decision point, never permission for the LLM
to silently invent a topology. Run:

```text
python tools/pcb_design/resolve_manufacturer_guidance.py .
```

The command warns the user and offers exactly two ways forward:

- supply a manufacturer reference design that has first been promoted into the
  project source ledger and electrical-freeze sources, then review at least one
  of its recommendations into the component record;
- explicitly authorize a custom LLM circuit, recording the human approver,
  approval reference, project-specific constraints and applicable approved
  design-brief requirement IDs.

Choosing neither leaves generation blocked. The framework never selects an
option or invents an approval for the user. A custom authorization only permits
synthesis; it does not replace worst-case analysis, ERC, audit or validation.
It is recorded before circuit decisions exist. Each later freeze decision that
implements the custom circuit cites the approval through `authorization_refs`;
together those decisions must cover every authorized requirement.
Recording either choice returns manufacturer guidance to `draft`; it must be
reviewed again after synthesis before the electrical freeze can pass.

For each applicable recommendation record its category, exact statement,
conditions, source, page/figure/table locator and one decision:

- `adopted`: explain where it is implemented;
- `deviated`: bind exactly one deviation with the change, reason, worst-case
  analysis IDs, `verified` status and validation evidence;
- `not_applicable`: explain why the published condition does not apply.

If no applicable guidance exists, use `no_applicable_guidance`, an empty
recommendation list and a specific reason. This records a completed search; it
is not permission to skip the search.

The electrical freeze hashes this file. The audit request and sealed independent
audit bind the same hash and include `manufacturer_guidance` as a required audit
scope. Any later edit invalidates generation authorization.

Manufacturer circuits remain recommendations, not guaranteed proof. Reuse their
topology and design method where the operating conditions match, then verify all
guaranteed limits and project-specific deviations independently.
