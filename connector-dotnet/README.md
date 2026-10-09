# Gateway (.NET 8 minimal API)

A small secured front door for the Python service. The Power Platform custom connector calls this gateway,
not the Python API directly.

| Concern | Implementation |
|---|---|
| Authentication | `X-Api-Key` checked against `Gateway:ApiKeys` with SHA-256 + constant-time comparison; several keys allowed for rotation |
| Rate limiting | ASP.NET Core fixed-window limiter, partitioned per API key fingerprint (default 60 req/min) → `429` |
| Upstream trust | Adds `X-Gateway-Key` (shared secret); any client-supplied value is dropped. The Python API rejects calls without it when `CIC_GATEWAY_SHARED_SECRET` is set |
| Identity | Forwards `X-User-Id` (who is acting) and `X-Correlation-Id` (generated if missing) |
| Limits | 1 MiB request body; upstream timeout 120 s; `502` when the API is unreachable |
| Logging | Key fingerprint only (never the key), method, path, status, correlation id |

## Run

```bash
cd connector-dotnet
dotnet test                       # xUnit tests with WebApplicationFactory and a stub upstream
Gateway__UpstreamBaseUrl=http://localhost:8000/ \
Gateway__ApiKeys__0=dev-key \
Gateway__UpstreamSharedSecret=dev-secret \
dotnet run --project src/Gateway
curl -H "X-Api-Key: dev-key" -H "X-User-Id: u.reviewer" http://localhost:5000/api/health
```

In Azure the keys and shared secret come from Key Vault via Container Apps secrets (see `infra/terraform`).

## Production hardening (roadmap)

* Replace API keys with Entra ID (OAuth 2.0) on the connector and validate JWTs here; derive `X-User-Id`
  from the token instead of trusting a header.
* Or put Azure API Management in front and retire this gateway; the policies map one-to-one.
