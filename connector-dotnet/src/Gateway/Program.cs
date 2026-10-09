using System.Threading.RateLimiting;
using Gateway;
using Microsoft.AspNetCore.RateLimiting;
using Microsoft.Extensions.Options;

var builder = WebApplication.CreateBuilder(args);

builder.Services
    .AddOptions<GatewayOptions>()
    .Bind(builder.Configuration.GetSection(GatewayOptions.SectionName))
    .Validate(o => Uri.TryCreate(o.UpstreamBaseUrl, UriKind.Absolute, out _), "Gateway:UpstreamBaseUrl must be absolute")
    .Validate(o => o.PermitLimit > 0 && o.WindowSeconds > 0, "Rate limit settings must be positive")
    .ValidateOnStart();

builder.Services.AddSingleton<ApiKeyValidator>();

builder.Services.AddHttpClient(ProxyHandler.UpstreamClient, (sp, client) =>
{
    var opts = sp.GetRequiredService<IOptions<GatewayOptions>>().Value;
    var baseUrl = opts.UpstreamBaseUrl.EndsWith('/') ? opts.UpstreamBaseUrl : opts.UpstreamBaseUrl + "/";
    client.BaseAddress = new Uri(baseUrl);
    client.Timeout = TimeSpan.FromSeconds(opts.UpstreamTimeoutSeconds);
});

builder.Services.AddRateLimiter(limiter =>
{
    limiter.RejectionStatusCode = StatusCodes.Status429TooManyRequests;
    limiter.AddPolicy("per-api-key", context =>
    {
        var opts = context.RequestServices.GetRequiredService<IOptionsMonitor<GatewayOptions>>().CurrentValue;
        var partition = ApiKeyValidator.Fingerprint(context.Request.Headers[ApiKeyValidator.HeaderName].ToString());
        return RateLimitPartition.GetFixedWindowLimiter(partition, _ => new FixedWindowRateLimiterOptions
        {
            PermitLimit = opts.PermitLimit,
            Window = TimeSpan.FromSeconds(opts.WindowSeconds),
            QueueLimit = 0,
            AutoReplenishment = true,
        });
    });
});

var app = builder.Build();

app.UseRateLimiter();

app.MapGet("/healthz", () => Results.Ok(new { status = "ok" }));

app.Map("/api/{**path}", ProxyHandler.HandleAsync).RequireRateLimiting("per-api-key");

app.Run();

/// <summary>Exposed for WebApplicationFactory in tests.</summary>
public partial class Program
{
}
