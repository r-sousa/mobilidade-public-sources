# BI-CSP fresh campaign: transport diagnosis and local fallback

The public GitHub Actions worker is deliberately serial and uses an eight-second minimum gap after the preceding HTTP response. The standard runner resolved the official hostname and reached TCP 443, but TLS negotiation reset before HTTP. A single curl TLS 1.2 pilot (certificate verification enabled) also failed before HTTP. No commercial proxy, IP pinning, certificate bypass, or parallel querying was introduced.

If an approved Python execution environment can access the official BI-CSP source, use the same campaign state and adapter with local checkpoint storage. Only run one acquisition worker at a time. Retrieve and verify the current private checkpoint from the established private sink, place its gzip state in a local directory named by a CURRENT pointer, and call:
```sh
python src/mn_public_acquisition/local_resume.py --request extraction_requests/MN-BICSP-20261218-FRESH.json --local-root /approved/private/checkpoint-directory
```
The local runner uses standard urllib and the execution environment's configured HTTPS route; it does not export credentials or proxy settings. It writes complete atomic local checkpoints after every attempt. A separate authorised GitHub connector can transfer checkpoint files to the existing private sink. No source records belong in the public repository. Do not assume persistence of an interactive execution environment after the session closes. Resume only from the latest verified checkpoint, preserving provider cooldown and campaign priority. Never merge historical or OpenStreetMap results into this campaign.
