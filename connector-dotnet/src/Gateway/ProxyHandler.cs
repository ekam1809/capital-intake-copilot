using Microsoft.Extensions.Options;

namespace Gateway;

/// <summary>Forwards authenticated requests to the Python API.</summary>
public static class ProxyHandler
{
    public const string UpstreamClient = "upstream";

    // Only these client headers are forwarded; everything else (including any client-supplied
    // X-Gateway-Key) is dropped.
    private static readonly string[] ForwardedHeaders = { "X-User-Id", "X-Correlation-Id", "Accept" };

    public static async Task HandleAsync(
        HttpContext context,
        string? path,
        ApiKeyValidator validator,
        IHttpClientFactory clientFactory,
        IOptionsMonitor<GatewayOptions> options,
        ILoggerFactory loggerFactory)
    {
        var logger = loggerFactory.CreateLogger("Gateway.Proxy");
        var apiKey = context.Request.Headers[ApiKeyValidator.HeaderName].ToString();
        if (!validator.IsValid(apiKey))
        {
            logger.LogWarning("Rejected request with invalid API key {Fingerprint}", ApiKeyValidator.Fingerprint(apiKey));
            context.Response.StatusCode = StatusCodes.Status401Unauthorized;
            await context.Response.WriteAsJsonAsync(new { detail = "missing or invalid API key" });
            return;
        }

        var opts = options.CurrentValue;
        if (context.Request.ContentLength is { } length && length > opts.MaxRequestBodyBytes)
        {
            context.Response.StatusCode = StatusCodes.Status413PayloadTooLarge;
            return;
        }

        var correlationId = context.Request.Headers["X-Correlation-Id"].ToString();
        if (string.IsNullOrEmpty(correlationId))
        {
            correlationId = Guid.NewGuid().ToString("N");
        }

        var target = (path ?? string.Empty) + context.Request.QueryString.Value;
        using var upstreamRequest = new HttpRequestMessage(new HttpMethod(context.Request.Method), target);

        var method = context.Request.Method;
        if (HttpMethods.IsPost(method) || HttpMethods.IsPut(method) || HttpMethods.IsPatch(method))
        {
            upstreamRequest.Content = new StreamContent(context.Request.Body);
            if (!string.IsNullOrEmpty(context.Request.ContentType))
            {
                upstreamRequest.Content.Headers.TryAddWithoutValidation("Content-Type", context.Request.ContentType);
            }
        }

        foreach (var header in ForwardedHeaders)
        {
            if (context.Request.Headers.TryGetValue(header, out var value))
            {
                upstreamRequest.Headers.TryAddWithoutValidation(header, value.ToString());
            }
        }

        upstreamRequest.Headers.Remove("X-Correlation-Id");
        upstreamRequest.Headers.TryAddWithoutValidation("X-Correlation-Id", correlationId);
        upstreamRequest.Headers.TryAddWithoutValidation("X-Gateway-Key", opts.UpstreamSharedSecret);
        upstreamRequest.Headers.TryAddWithoutValidation("X-Api-Client", ApiKeyValidator.Fingerprint(apiKey));

        var client = clientFactory.CreateClient(UpstreamClient);
        HttpResponseMessage upstreamResponse;
        try
        {
            upstreamResponse = await client.SendAsync(
                upstreamRequest, HttpCompletionOption.ResponseHeadersRead, context.RequestAborted);
        }
        catch (Exception ex) when (ex is HttpRequestException or TaskCanceledException)
        {
            logger.LogError(ex, "Upstream call failed for {Path} ({CorrelationId})", path, correlationId);
            context.Response.StatusCode = StatusCodes.Status502BadGateway;
            await context.Response.WriteAsJsonAsync(new { detail = "upstream unavailable", correlationId });
            return;
        }

        using (upstreamResponse)
        {
            context.Response.StatusCode = (int)upstreamResponse.StatusCode;
            context.Response.Headers["X-Correlation-Id"] = correlationId;
            var contentType = upstreamResponse.Content.Headers.ContentType?.ToString();
            if (!string.IsNullOrEmpty(contentType))
            {
                context.Response.ContentType = contentType;
            }

            await upstreamResponse.Content.CopyToAsync(context.Response.Body, context.RequestAborted);
        }

        logger.LogInformation(
            "{Method} {Path} -> {Status} client={Client} correlation={CorrelationId}",
            context.Request.Method, path, context.Response.StatusCode, ApiKeyValidator.Fingerprint(apiKey), correlationId);
    }
}
