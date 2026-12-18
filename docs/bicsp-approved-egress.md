# BI-CSP: controlled provider-approved HTTPS route

## Verified diagnosis, 18 December 2026

- Ubuntu GitHub-hosted direct DNS and TCP to BI-CSP succeeded, but TLS negotiation reset before HTTP. A single verified curl TLS 1.2 attempt also failed.
- macOS GitHub-hosted standard runner also received a connection reset before HTTP. The existing campaign paused with nine successful priority units and 470 pending.
- GitHub-hosted Linux control connections to SPMS, the SNS Transparency Portal and ERS all completed verified TLS. This narrows the issue to the BI-CSP-specific path or the server's handling of traffic from the tested networks; it does not establish a deliberate provider block.
- A single diagnostic request for the same pending unit via the ChatGPT environment's configured HTTPS transport returned 200, with valid JSON, a response timestamp on 18 December, and no positive cache-hit indicator. The response has not been ingested into the production campaign. HTTP response metadata cannot establish each field's update date or rule out intermediary caching.
- The official SNS open-data functional-unit dataset was inspected via its catalogue API. It describes totals by CSP area; it cannot replace an individual-unit physical-address inventory.
- The SDM public directory was identified as a potential official master-data route; its equivalence and accessibility are not established.

## Opt-in acquisition configuration

The scheduled/public workflow is not automatically pointed at an unverified proxy. A separate manually dispatched GitHub Actions workflow supports an HTTPS intermediary supplied and authorised by the organisation and source operator. This is not a means of evading provider access controls. Respect any SPMS network access restrictions or rate limits; arrange approved network access or an official bulk export if required.

1. Establish an authorised institutional HTTPS CONNECT proxy reachable from GitHub runners and permitted to access BI-CSP. Do not copy the ChatGPT runtime's connection configuration or use an untrusted public proxy.
2. Store the authorised endpoint and any required credentials in the repository's Actions secret `BI_CSP_APPROVED_HTTPS_PROXY` (HTTPS scheme; never post credentials in chat, logs, or repository files).
3. From Actions, run **Mobilidade Norte — BI-CSP approved institutional HTTPS egress**, explicitly confirming the provider-approved route.
4. The worker uses one initial pending-unit transport pilot, then serial acquisition if reachable; minimum eight seconds after response completion, conservative failure cooldowns, existing private sink and source-only evidence. It does not merge other vintages or sources. HTTPS verification remains enabled for proxy and destination. The scoped subprocess receives no GitHub credentials, and the proxy setting is not exported to GitHub API calls. An absent or invalid secret prevents source requests.

The workflow and transport are offline-tested, not validated with a real institutional proxy. A provider-approved endpoint must be supplied before activation. A provider bulk export from the authoritative ACSS master data is preferable if available.
