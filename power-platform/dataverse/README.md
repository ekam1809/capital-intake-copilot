# Dataverse schema

`schema.json` defines four tables (publisher prefix `cic`):

| Table | Purpose | Key columns |
|---|---|---|
| `cic_capitalrequest` | Mirror of API requests for model-driven views, Power BI and Power Pages | request id (alternate key), state, approval amount, DOA level, risk band |
| `cic_approval` | One row per approval card / decision | request id, status, approver UPN, DOA level, amount, comment, audit seq |
| `cic_exception` | Readiness exceptions routed back to requesters | rule id, severity, category, resolved |
| `cic_doaapprover` | Maps Entra ID UPNs to API user ids and DOA levels | UPN, API user id, level, limit |

The system of record for state and the audit trail is the API's database (append-only, hash-chained).
Dataverse holds an operational mirror for Power Platform experiences. If the two ever disagree, the API
wins; the flow writes to Dataverse only after the API accepts a decision.

Create the tables in a solution (maker portal → Solutions → New → Table) or script them with
`pac` / the Dataverse Web API using the definitions above. Assign the security roles listed in
`schema.json` to Entra ID groups through Dataverse teams.
