# UI, API, data and architecture contracts

## UI fields
Record exact label, screen, type, required indicator, default, allowed values, observed validation, editability, visibility, evidence and unknowns. A required marker is not proof of server validation. Separate responsive behavior observed at specific viewport sizes from guesses.

## API observations
For each authorized captured request record method, sanitized path template, status, content type, observed request/response keys and types, pagination, role/context, source record and limitations. Remove personal values and credentials. Never replay requests. Do not guess undocumented endpoints. A captured response is one example, not a complete API schema. A POST can be a read or a write; classify by observed semantics, not verb alone.

## Data model
Maintain three separate views: observed entities/fields (from UI or payload), inferred logical relationships (with rationale), and actual physical schema (only from authorized schema or source evidence). Record nullability, unique keys, foreign keys, indexes and transactions only where proven. Do not claim a DB engine from naming conventions. Track lifecycle, ownership, retention, tenant keys and audit evidence. Proposed reconstruction schema belongs in DESIGN.

## Architecture and permissions
Record components, interfaces, trust boundaries and data flows with evidence IDs per edge. Headers may suggest infrastructure, not establish private topology. Distinguish UI permission visibility, documented rights and demonstrated backend enforcement. Never equate a hidden button with access control. Unknowns include service topology, secrets, deployment, concurrency, caching and retry behavior if unobserved.

## Nonfunctional characteristics
Record measured values with test scope, date, sample size and method. Passive timing is not a load test. Do not conduct load testing. Identify offline/sync behavior only from authorized artifacts; do not infer conflict handling. Clearly separate observed behavior from design targets.
