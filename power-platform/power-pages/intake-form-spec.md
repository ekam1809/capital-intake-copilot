# Power Pages intake form — specification

An authenticated Power Pages site lets field engineers and contractors submit requests without Teams access.

## Access

* Identity provider: Microsoft Entra ID (workforce) only; local sign-up disabled.
* Web role `CIC Requester` (mapped from Entra group `sg-cic-requesters`) can create `cic_capitalrequest`
  rows and read their own. Table permission scope: *Contact* (own records).
* No anonymous access. Site in the same environment as the solution (dev/test/prod).

## Form: "New capital request" (basic form on `cic_capitalrequest`, mode Insert)

| Section | Field | Control | Validation |
|---|---|---|---|
| Project | Title (`cic_title`) | Text | Required, ≤ 300 chars |
| Project | Project type (`cic_projecttype`) | Choice | Required |
| Project | Facility (`cic_facility`) | Lookup-style autocomplete from gazetteer list | Required |
| Project | Operator (`cic_operator`) | Choice (operators in gazetteer) | Required |
| Scope | Description | Multiline (min 25 words, shows the 5 scope prompts: need, work, location, outage/schedule, outcome) | Required; client-side word count |
| Cost | Base estimate (`cic_baseestimate`) | Currency (CAD) | Required, > 0 |
| Cost | AACE class (`cic_estimateclass`) | Choice 1–5 with tooltip of accuracy ranges | Required; class 5 shows warning |
| Cost | Contingency % (`cic_contingencypct`) | Decimal | 0–40 |
| Schedule | Target in-service (`cic_targetinservice`) | Date | Future date |
| Risk flags | HCA, hot work, outage required, water crossings (number), wetlands, new right-of-way, regulator filing required, Indigenous engagement required, long-lead items | Toggles / number | — |
| Documents | Scope of work, basis of estimate, risk assessment, environmental screening, regulatory assessment, schedule | File upload (SharePoint document location) | Required set mirrors `config/readiness_rules.yaml` |

## Submission

1. On save, a Power Automate flow (*When a row is added*, `cic_source = power_pages`) calls
   **SubmitRequest** with `process = true` using the requester's mapped API user id.
2. The response's `id`, `state` and `exceptions` are written back to the row and to `cic_exception`.
3. The confirmation page shows either "Routed for approval (level Lx)" or the list of exceptions with a
   link to edit and resubmit (**ResubmitRequest**).

## Accessibility and UX

* WCAG 2.1 AA: labels on every input, error summary at top, no colour-only status.
* Helper text explains that the assistant drafts documents for review and **cannot approve** funding.
* Save-as-draft enabled; drafts are not sent to the API until submitted.
