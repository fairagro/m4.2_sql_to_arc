# Design

## Context

See proposal.md. Five mapped entities already have ARCtrl `.Comments`. Investigation alone gets a synthetic `RDI URL`
Comment from config. JSON arrays on entity views were rejected: the original view contract uses JSON only when normal
1–n SQL rows are impractical; Comments match the `contact` / `publication` pattern.

## Goals / Non-Goals

**Goals:** Optional `comment` view; stream + attach to five entities; stable order via optional `row_index`; keep
`RDI URL`; document ARC vs OA comments.

**Non-Goals:** JSON `comments` columns; OntologyAnnotation comments; separate ARC-level comments modelling.

## Decisions

1. **Dedicated `comment` view (not JSON on five entities)** Chose a sixth view with `investigation_ref` + `target_type`
   / `target_ref` + `name` / `value` — reasoning: same pattern as contact/publication; no JSON parsing; fits “JSON only
   as last resort”.

2. **Optional `row_index` for stable order** ARCtrl and RO-Crate preserve list order (`comment` is an array on the
   entity). SQL without `ORDER BY` has no stable order. Chose optional integer `row_index` (apply ascending; nulls after
   indexed rows for that target) — reasoning: producers who care about order set it; others omit it and accept
   stream/encounter order. Do not invent order beyond that.

3. **Targeting mirrors contact/publication** `target_type` ∈ {investigation, study, assay, contact, publication}.
   - investigation: `target_ref` NULL or equal to `investigation_ref`
   - study / assay: `target_ref` = that entity’s `identifier`
   - publication: match first non-null of `doi`, `pubmed_id`, `title` to `target_ref`
   - contact: match `email` to `target_ref` when present; else `last_name` + `/` + `first_name` Zero or multiple matches
     → warn + skip. Document keys in the view contract.

4. **RDI URL dedupe by name only** Reserved name `RDI URL`; no general unique-by-name rule (multiple `subject […]`
   Comments allowed).

5. **Out of scope: OntologyAnnotation and ARC alias** Unchanged — OA Comments not in RO-Crate;
   `ARC.Comments is Investigation.Comments` after wrap.

## Risks / Trade-offs

- [Risk] Contact/publication targeting ambiguity → Mitigation: document match keys; warn+skip on 0 or >1 matches
- [Risk] Unordered SQL streams → Mitigation: optional `row_index`; sort in Python (or `ORDER BY` when dialect allows)

## Migration Plan

1. Document `comment` view + targeting rules in `docs/sql_to_arc_database_views.md`.
2. Ship model, stream, attach, tests, empty/demo SQL.
3. RDIs add the view when ready; missing view stays non-fatal.
