namespace Gateway;

/// <summary>Configuration bound from the "Gateway" section (env vars: Gateway__UpstreamBaseUrl, ...).</summary>
public sealed class GatewayOptions
{
    public const string SectionName = "Gateway";

    /// <summary>Base URL of the Python API, e.g. http://cic-api:8000/.</summary>
    public string UpstreamBaseUrl { get; set; } = "http://localhost:8000/";

    /// <summary>Accepted client API keys. Multiple keys allow zero-downtime rotation.</summary>
    public List<string> ApiKeys { get; set; } = new();

    /// <summary>Shared secret sent upstream as X-Gateway-Key so the API rejects calls that bypass the gateway.</summary>
    public string UpstreamSharedSecret { get; set; } = string.Empty;

    /// <summary>Requests allowed per API key per window.</summary>
    public int PermitLimit { get; set; } = 60;

    public int WindowSeconds { get; set; } = 60;

    public int UpstreamTimeoutSeconds { get; set; } = 120;

    /// <summary>Maximum accepted request body in bytes.</summary>
    public long MaxRequestBodyBytes { get; set; } = 1_048_576;
}
