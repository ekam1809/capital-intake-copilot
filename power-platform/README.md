# Power Platform layer

Reference and importable artifacts that put the API in front of business users. They are designed to
live in one solution (`CapitalIntakeCopilot`) and be promoted dev → test → prod as a managed solution.

| Folder | Artifact | How to use |
|---|---|---|
| `connector/` | Custom connector: `apiDefinition.swagger.json` (Swagger 2.0) + `apiProperties.json` | Import with `paconn create --api-def connector/apiDefinition.swagger.json --api-prop connector/apiProperties.json`, or Custom connectors → Import an OpenAPI file. Set `host` to the gateway FQDN (Terraform output `gateway_url`). |
| `copilot-studio/topics/` | Topic YAML: submit request, check status, ask about evidence, escalate | Create a topic, open the code editor, paste, then re-bind the connector action to your connection reference (`cr_capitalintakecopilot`). |
| `adaptive-cards/` | Teams approval card (Adaptive Card 1.4) + `sample-data.json` | Paste into the Adaptive Card designer with the sample data to preview; used by the approval flow. |
| `power-automate/` | `approval-flow.json` (reference definition) + `BUILD-GUIDE.md` | Build the flow in the designer following the guide; the JSON shows actions and expressions. |
| `dataverse/` | `schema.json` (4 tables + security roles) | Create tables in the solution; populate `cic_doaapprover`. |
| `power-pages/` | `intake-form-spec.md` | Specification for an authenticated intake form that calls the connector. |

Notes:

* The connector authenticates to the **gateway** with an API key; the user acting is passed in
  `X-User-Id`. Production should move the connector to Entra ID OAuth and derive the user from the token
  (see `connector-dotnet/README.md`).
* The flow never decides. It relays the approver's choice to the API, which enforces role, DOA and
  segregation of duties and returns 403 when a decision isn't allowed.
* Copilot Studio YAML schema details can change between releases; if the code editor rejects a node,
  recreate that node in the canvas using the same names and bindings.
