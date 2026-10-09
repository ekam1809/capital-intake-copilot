using System.Security.Cryptography;
using System.Text;
using Microsoft.Extensions.Options;

namespace Gateway;

/// <summary>Constant-time API key validation against the configured key set.</summary>
public sealed class ApiKeyValidator
{
    public const string HeaderName = "X-Api-Key";

    private readonly IOptionsMonitor<GatewayOptions> _options;

    public ApiKeyValidator(IOptionsMonitor<GatewayOptions> options) => _options = options;

    public bool IsValid(string? presented)
    {
        if (string.IsNullOrEmpty(presented))
        {
            return false;
        }

        var presentedHash = SHA256.HashData(Encoding.UTF8.GetBytes(presented));
        var match = false;
        foreach (var key in _options.CurrentValue.ApiKeys)
        {
            if (string.IsNullOrEmpty(key))
            {
                continue;
            }

            var keyHash = SHA256.HashData(Encoding.UTF8.GetBytes(key));
            // Compare every key (no early exit) so timing does not reveal which key matched.
            match |= CryptographicOperations.FixedTimeEquals(presentedHash, keyHash);
        }

        return match;
    }

    /// <summary>Short, non-reversible identifier for a key, used as the rate-limit partition and in logs.</summary>
    public static string Fingerprint(string? key)
    {
        if (string.IsNullOrEmpty(key))
        {
            return "anonymous";
        }

        var hash = SHA256.HashData(Encoding.UTF8.GetBytes(key));
        return Convert.ToHexString(hash, 0, 6).ToLowerInvariant();
    }
}
