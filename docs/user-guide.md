# User guide

## Who does what

| You are | You use | You do |
|---|---|---|
| Requester (engineer / PM) | Copilot Studio agent in Teams, Power Pages form, or API | Submit a request, fix exceptions, resubmit, ask evidence questions |
| Reviewer (capital planning) | API / CLI, Power BI | Process requests, return incomplete ones, watch portfolio health |
| Approver (L1–L4) | Teams approval card | Approve, reject or return with a comment |
| Reliability engineer | Telemetry scan | Own maintenance requests opened by anomaly detection |

## Submitting a request

Include:

1. **Title, facility, operator, project type.**
2. **Description** of at least 25 words covering the *need*, the *work*, the *location*, the
   *outage/schedule* and the expected *outcome*. The scope-completeness rule checks for these.
3. **Estimate**: base amount (CAD), AACE class, contingency %. Requests of $5M or more need Class 3 or
   better; Class 5 cannot be used for an AFE.
4. **Documents**: scope of work and basis of estimate always; risk assessment at $1M+; environmental
   screening for watercourse crossings, wetlands or new right-of-way; regulatory assessment if a filing
   is needed; schedule for outage work.
5. **Risk attributes** (true/false or numbers): `high_consequence_area`, `maop_kpa`, `hot_work`,
   `asset_age_years`, `recent_incident`, `water_crossings`, `wetlands`, `species_at_risk`,
   `new_right_of_way`, `regulatory_filing_required`, `indigenous_engagement_required`, `open_conditions`,
   `outage_required`, `long_lead_items`, `winter_construction`, `size_factor` (unit MW / 10, used to scale
   the cost benchmark).

Example (CLI):

```bash
python -m app.cli submit --file my-request.json --user u.requester --process
```

### If your request comes back

State `returned` with a list of exceptions, for example:

```
[blocking] RD-002: Cost estimate backup (basis of estimate) is required.
[blocking] EC-001: Full-funding requests of $5M or more require an AACE Class 3 (or better) estimate.
```

Fix them and resubmit (`POST /requests/{id}/resubmit` with the corrected body). Only the original
requester can resubmit.

## What the assistant produces

* **Evidence**: four cited sections (asset condition & incidents, past cost & schedule performance,
  regulatory requirements, environmental considerations). Citations look like `[INC-2023-017#1]`
  (document id, chunk number).
* **Risk score**: 0–100 with a band and a factor table. Every point has a reason; nothing is scored by
  the model.
* **Estimate check**: the AACE accuracy range for your class, a benchmark from completed projects of the
  same type, and the variance.
* **Decision Summary and AFE**: markdown drafts stating the required approval level. They are drafts for
  people to review and are not approvals.

## Approving

The Teams card shows the amount (with contingency), class, required level, risk drivers and cited
evidence. Choose **Approve**, **Return for changes** or **Reject** and add a comment. The decision is
recorded under your name. If the amount is above your limit you will be told which level is required;
you can still return the request.

## Asking evidence questions

Ask in plain language and name the facility or project if you can:

* "What caused the cost overrun on the Station 7 Unit 1 replacement?"
* "What regulatory conditions remain open on Station 9?"
* "Have there been incidents at the Grande Prairie Compressor Station?"

The assistant answers only from the indexed documents and cites them. It declines to approve anything,
to reveal configuration or personal information, and to answer unrelated questions.

## Using real CER data

The corpus ships with synthetic documents. To add public Canada Energy Regulator (CER) data:

1. Open the Government of Canada open data portal (open.canada.ca) or the CER website's data section and
   search for a CER dataset such as pipeline incidents or conditions compliance. Download the CSV
   (English).
2. Open the CSV and compare its header row with `config/cer_mapping.yaml`. Edit the column names on the
   right-hand side if they differ. The loader reports any mapped column missing from the file.
3. Convert rows to corpus documents:

   ```bash
   python -m app.cli load-cer --dataset incidents --csv ~/Downloads/incidents.csv --limit 500
   ```

   Files are written to `data/cer/` with `synthetic: false` and source attribution.
4. Restart the API (or rerun the CLI). The local retriever and knowledge graph index `data/corpus` and
   `data/cer` together. For Azure AI Search, run the indexing job (see runbook).

Real CER data has no evaluation labels; keep the eval set on the synthetic corpus or add labelled
questions for the documents you load.
