using System.Net;
using System.Net.Http.Json;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Xunit;

namespace Gateway.Tests;

/// <summary>Captures what the gateway sends upstream and returns a canned response.</summary>
public sealed class StubUpstreamHandler : HttpMessageHandler
{
    public List<HttpRequestMessage> Requests { get; } = new();
    public List<string> Bodies { get; } = new();
    public HttpStatusCode StatusToReturn { get; set; } = HttpStatusCode.OK;
    public bool Throw { get; set; }

    protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct)
    {
        if (Throw)
        {
            throw new HttpRequestException("connection refused");
        }

        Requests.Add(request);
        Bodies.Add(request.Content is null ? string.Empty : await request.Content.ReadAsStringAsync(ct));
        return new HttpResponseMessage(StatusToReturn)
        {
            Content = JsonContent.Create(new { path = request.RequestUri!.PathAndQuery }),
        };
    }
}

public sealed class GatewayFactory : WebApplicationFactory<Program>
{
    public StubUpstreamHandler Upstream { get; } = new();
    public int PermitLimit { get; init; } = 100;

    protected override void ConfigureWebHost(IWebHostBuilder builder)
    {
        builder.ConfigureAppConfiguration((_, config) =>
        {
            config.AddInMemoryCollection(new Dictionary<string, string?>
            {
                ["Gateway:UpstreamBaseUrl"] = "http://upstream.test/",
                ["Gateway:ApiKeys:0"] = "key-current",
                ["Gateway:ApiKeys:1"] = "key-previous",
                ["Gateway:UpstreamSharedSecret"] = "shared-secret",
                ["Gateway:PermitLimit"] = PermitLimit.ToString(),
                ["Gateway:WindowSeconds"] = "60",
            });
        });
        builder.ConfigureServices(services =>
        {
            services.AddHttpClient(ProxyHandler.UpstreamClient)
                .ConfigurePrimaryHttpMessageHandler(() => Upstream);
        });
    }
}

public class GatewayTests
{
    private static HttpRequestMessage Get(string url, string? key = "key-current")
    {
        var msg = new HttpRequestMessage(HttpMethod.Get, url);
        if (key is not null)
        {
            msg.Headers.Add("X-Api-Key", key);
        }

        msg.Headers.Add("X-User-Id", "u.evp");
        return msg;
    }

    [Fact]
    public async Task Health_IsAnonymous()
    {
        using var factory = new GatewayFactory();
        var response = await factory.CreateClient().GetAsync("/healthz");
        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
    }

    [Theory]
    [InlineData(null)]
    [InlineData("wrong-key")]
    public async Task MissingOrInvalidKey_Returns401_AndNeverCallsUpstream(string? key)
    {
        using var factory = new GatewayFactory();
        var response = await factory.CreateClient().SendAsync(Get("/api/requests", key));
        Assert.Equal(HttpStatusCode.Unauthorized, response.StatusCode);
        Assert.Empty(factory.Upstream.Requests);
    }

    [Theory]
    [InlineData("key-current")]
    [InlineData("key-previous")]
    public async Task ValidKey_ForwardsPathQueryAndIdentity(string key)
    {
        using var factory = new GatewayFactory();
        var response = await factory.CreateClient().SendAsync(Get("/api/requests?state=pending_approval", key));

        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        var sent = Assert.Single(factory.Upstream.Requests);
        Assert.Equal("/requests?state=pending_approval", sent.RequestUri!.PathAndQuery);
        Assert.Equal("u.evp", sent.Headers.GetValues("X-User-Id").Single());
        Assert.Equal("shared-secret", sent.Headers.GetValues("X-Gateway-Key").Single());
        Assert.True(response.Headers.Contains("X-Correlation-Id"));
    }

    [Fact]
    public async Task ClientCannotSpoofGatewaySecret()
    {
        using var factory = new GatewayFactory();
        var request = Get("/api/requests");
        request.Headers.Add("X-Gateway-Key", "attacker-value");
        await factory.CreateClient().SendAsync(request);

        var sent = Assert.Single(factory.Upstream.Requests);
        Assert.Equal(new[] { "shared-secret" }, sent.Headers.GetValues("X-Gateway-Key"));
    }

    [Fact]
    public async Task PostBody_IsForwarded()
    {
        using var factory = new GatewayFactory();
        var request = new HttpRequestMessage(HttpMethod.Post, "/api/requests/CPR-1/decision")
        {
            Content = JsonContent.Create(new { decision = "approve", comment = "ok" }),
        };
        request.Headers.Add("X-Api-Key", "key-current");
        request.Headers.Add("X-User-Id", "u.evp");

        var response = await factory.CreateClient().SendAsync(request);

        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        Assert.Contains("\"decision\":\"approve\"", factory.Upstream.Bodies.Single());
        Assert.Equal(HttpMethod.Post, factory.Upstream.Requests.Single().Method);
    }

    [Fact]
    public async Task UpstreamStatus_IsPreserved()
    {
        using var factory = new GatewayFactory();
        factory.Upstream.StatusToReturn = HttpStatusCode.Forbidden;
        var response = await factory.CreateClient().SendAsync(Get("/api/requests/CPR-1/decision"));
        Assert.Equal(HttpStatusCode.Forbidden, response.StatusCode);
    }

    [Fact]
    public async Task UpstreamFailure_Returns502()
    {
        using var factory = new GatewayFactory();
        factory.Upstream.Throw = true;
        var response = await factory.CreateClient().SendAsync(Get("/api/health"));
        Assert.Equal(HttpStatusCode.BadGateway, response.StatusCode);
    }

    [Fact]
    public async Task RateLimit_Returns429_AfterPermitLimit()
    {
        using var factory = new GatewayFactory { PermitLimit = 3 };
        var client = factory.CreateClient();
        var statuses = new List<HttpStatusCode>();
        for (var i = 0; i < 5; i++)
        {
            statuses.Add((await client.SendAsync(Get("/api/requests"))).StatusCode);
        }

        Assert.Equal(3, statuses.Count(s => s == HttpStatusCode.OK));
        Assert.Equal(HttpStatusCode.TooManyRequests, statuses.Last());
    }

    [Fact]
    public void Fingerprint_IsStableAndNonReversible()
    {
        Assert.Equal("anonymous", ApiKeyValidator.Fingerprint(null));
        var fp = ApiKeyValidator.Fingerprint("key-current");
        Assert.Equal(12, fp.Length);
        Assert.Equal(fp, ApiKeyValidator.Fingerprint("key-current"));
        Assert.DoesNotContain("key", fp);
    }
}
