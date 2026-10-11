# Teams approval flow — build guide

`approval-flow.json` is a **reference** definition showing the logic and expressions. Build the flow in
the Power Automate designer (inside a solution) using the steps below; the designer generates the
connection references for your environment.

## Prerequisites

1. The custom connector in `../connector/` is imported into the same solution and a connection exists
   (gateway API key from Key Vault).
2. Dataverse tables from `../dataverse/` are created: `cic_approval`, `cic_doaapprover`.
3. `cic_doaapprover` is populated: one row per approver with `cic_level` (L1–L4), `cic_upn`
   (Entra ID UPN) and `cic_userid` (the id the API knows, e.g. `u.evp`).
4. A Teams team/channel for capital planning notifications.

## Steps

1. **Trigger**: *Recurrence*, every 15 minutes. (Alternative: Dataverse *When a row is added or modified*
   on a request mirror table, if you sync requests into Dataverse.)
2. **Capital Intake Copilot → List requests** with `state = pending_approval`, `X-User-Id` = a service
   reviewer id (environment variable `cic_ServiceUserId`).
3. **Apply to each** request (concurrency 1):
   1. **Dataverse → List rows** on `cic_approvals` filtered by `cic_requestid` and `cic_status eq 'card_sent'`.
      Continue only if no rows (prevents duplicate cards).
   2. **Capital Intake Copilot → Get request status**.
   3. **Dataverse → List rows** on `cic_doaapprovers` where `cic_level` equals `required_doa_level`.
      *Only the lowest level that covers the amount is asked; higher levels can also approve.*
   4. **Dataverse → Add a new row** to `cic_approvals` (`card_sent`, approver UPN, amount, level).
   5. **Teams → Post adaptive card and wait for a response** to the approver (user chat).
      Paste `../adaptive-cards/approval-card.json`; bind `${...}` placeholders to dynamic content
      (see `sample-data.json` for the fields). Set a 7-day timeout.
   6. **Dataverse → List rows** on `cic_doaapprovers` where `cic_upn` = responder UPN → get `cic_userid`.
      *The API identity is the person who actually responded, never the flow owner.*
   7. **Capital Intake Copilot → Record a human approval decision** with `X-User-Id` = that `cic_userid`,
      `decision` and `comment` from the card response.
   8. **Condition** on the status code (configure step 7 to *run after* success **and** failure):
      * `403` → post a channel message with the denial reason (DOA limit, role, or segregation of duties).
        The API is the authority; the flow never decides.
      * otherwise → **Dataverse → Update a row** on `cic_approvals` with the decision and comment.

## Governance notes

* The flow runs as a service account but every decision is attributed to the responder; the API rejects
  decisions whose user lacks the approver role or DOA limit.
* Keep the flow in a managed solution; promote dev → test → prod with environment variables for the
  service user id, Teams ids and connection references (see `docs/governance.md`).
* Turn on flow run history retention and export it to Log Analytics for audit correlation.
