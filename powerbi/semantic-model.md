# Portfolio Health — Power BI semantic model

Source: CSV files written by `python -m app.cli report` (or the demo) to `var/exports/`. In Azure, point
the same tables at the Postgres `project_requests` table (JSON columns flattened by a view) or at the
Dataverse mirror tables.

## Tables

| Table | File | Grain | Key |
|---|---|---|---|
| `fact_requests` | `fact_requests.csv` | one row per capital request | `request_id` |
| `fact_transitions` | `fact_transitions.csv` | one row per state transition | `request_id` + `seq` |
| `fact_decisions` | `fact_decisions.csv` | one row per human decision | `request_id` + `at` |
| `fact_exceptions` | `fact_exceptions.csv` | one row per open readiness exception | `request_id` + `rule_id` |
| `dim_doa_level` | `dim_doa_level.csv` | delegation-of-authority levels | `level` |
| `dim_stage` | (calculated, below) | workflow stages in order | `stage` |
| `dim_date` | (calculated) | calendar | `Date` |

## Relationships (single direction, many → one)

* `fact_transitions[request_id]` → `fact_requests[request_id]`
* `fact_decisions[request_id]` → `fact_requests[request_id]`
* `fact_exceptions[request_id]` → `fact_requests[request_id]`
* `fact_requests[required_doa_level]` → `dim_doa_level[level]`
* `fact_decisions[doa_level]` → `dim_doa_level[level]` (inactive; activate with `USERELATIONSHIP`)
* `fact_requests[state]` → `dim_stage[stage]`
* `fact_requests[CreatedDate]` → `dim_date[Date]` (`CreatedDate = DATEVALUE(LEFT(fact_requests[created_at], 10))`)

## Calculated tables

```DAX
dim_stage =
DATATABLE (
    "stage", STRING, "stage_order", INTEGER, "stage_group", STRING,
    {
        { "submitted", 1, "Intake" },
        { "readiness_checked", 2, "AI analysis" },
        { "evidence_gathered", 3, "AI analysis" },
        { "scored", 4, "AI analysis" },
        { "drafted", 5, "AI analysis" },
        { "pending_approval", 6, "Awaiting decision" },
        { "returned", 7, "With requester" },
        { "approved", 8, "Closed" },
        { "rejected", 9, "Closed" }
    }
)

dim_date = CALENDAR ( DATE ( 2025, 1, 1 ), DATE ( 2028, 12, 31 ) )
```

## Measures

All measures live in a `_Measures` table; formats in brackets. The same definitions are in
`measures.dax` for Tabular Editor.

```DAX
Requests = COUNTROWS ( fact_requests )                                           -- [#,0]

Pipeline Amount = SUM ( fact_requests[approval_amount_cad] )                     -- [$#,0]

Requests In Flight =
CALCULATE ( [Requests], NOT fact_requests[state] IN { "approved", "rejected" } )

Pending Approval Amount =
CALCULATE ( [Pipeline Amount], fact_requests[state] = "pending_approval" )       -- [$#,0]

Approved Amount =
CALCULATE ( [Pipeline Amount], fact_requests[state] = "approved" )               -- [$#,0]

Approval Rate =
DIVIDE (
    CALCULATE ( [Requests], fact_requests[state] = "approved" ),
    CALCULATE ( [Requests], fact_requests[state] IN { "approved", "rejected" } )
)                                                                                 -- [0.0%]

Median Cycle Time (h) =
MEDIANX (
    FILTER ( fact_requests, NOT ISBLANK ( fact_requests[decision_hours] ) ),
    fact_requests[decision_hours]
)                                                                                 -- [#,0.0]

P90 Cycle Time (h) =
PERCENTILEX.INC (
    FILTER ( fact_requests, NOT ISBLANK ( fact_requests[decision_hours] ) ),
    fact_requests[decision_hours],
    0.9
)

Requests With Exceptions =
CALCULATE (
    DISTINCTCOUNT ( fact_transitions[request_id] ),
    fact_transitions[to_state] = "returned",
    fact_transitions[actor_type] <> "human"
)

Exception Rate = DIVIDE ( [Requests With Exceptions], [Requests] )               -- [0.0%]

Open Exceptions = COUNTROWS ( fact_exceptions )

Approvals By DOA =
CALCULATE (
    COUNTROWS ( fact_decisions ),
    fact_decisions[decision] = "approve",
    USERELATIONSHIP ( fact_decisions[doa_level], dim_doa_level[level] )
)

Approved Spend By Risk Band =
CALCULATE ( [Approved Amount], NOT ISBLANK ( fact_requests[risk_band] ) )         -- slice by risk_band

Avg Risk Score = AVERAGE ( fact_requests[risk_score] )                           -- [0.0]

Estimates Outside AACE Range =
CALCULATE ( [Requests], fact_requests[estimate_within_range] = "False" )

AI Guardrail Returns =
CALCULATE (
    COUNTROWS ( fact_transitions ),
    fact_transitions[actor_id] = "system:guardrail",
    fact_transitions[to_state] = "returned"
)

Telemetry-Initiated Requests =
CALCULATE ( [Requests], fact_requests[source] = "telemetry" )

Approvals Above Own Limit (should be 0) =
-- Governance tile: a decision whose amount exceeds the approver's DOA limit.
COUNTROWS (
    FILTER (
        ADDCOLUMNS (
            FILTER ( fact_decisions, fact_decisions[decision] = "approve" ),
            "limit", LOOKUPVALUE ( dim_doa_level[limit_cad], dim_doa_level[level], fact_decisions[doa_level] )
        ),
        NOT ISBLANK ( [limit] ) && fact_decisions[amount_cad] > [limit]
    )
)
```

## Report pages

1. **Pipeline** — funnel by `dim_stage[stage_order]` (Requests, Pipeline Amount), cards for In Flight,
   Pending Approval Amount, Approval Rate.
2. **Speed** — Median / P90 cycle time by month and by required DOA level; table of oldest pending items.
3. **Quality** — Exception Rate trend, Open Exceptions by rule id, Estimates Outside AACE Range,
   AI Guardrail Returns.
4. **Governance** — Approvals By DOA (stacked by level), Approved Spend By Risk Band,
   *Approvals Above Own Limit (should be 0)*, Telemetry-Initiated Requests.

Row-level security: role `Requester` filters `fact_requests[requester_id] = USERPRINCIPALNAME()` mapped via a
`dim_user` table; `Approver` and `Portfolio` roles see all rows.
