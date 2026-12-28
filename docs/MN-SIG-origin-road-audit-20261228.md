# MN-SIG origin and road QA pilot — 2026-12-28
Internal audit only. Existing F67/BGRI census counts and F18 facility access products remain authoritative; point 6 held until method stabilization.

- Reproduce the 640 baseline exclusions (1,947 residents) from the exact pinned BGRI origins and directed F18 graph.
- Distinguish missing mapped roads, deliberately excluded road categories, access restrictions, disconnected topology, vertex snapping and origin placement. A nearby mapped track is not proof of legal motor access. Compare full original dated OSM if obtainable; if not, distinguish current-vintage comparison.
- Pilot exact nearest reachable road segments against original vertex connections. This tests an attachment candidate, not a lawful final route, and must not silently eliminate barriers or one-way restrictions.
- Use original DGT COS2025 native vector residential codes 1.1.1.1/1.1.1.2/1.1.2.1/1.1.2.2 only. Weight intersecting residential polygon areas and keep resulting candidate in residential land. No allocation of census population among patches, no inferred dwelling count.
- Test finer artificialised-surface weighting from native DGT COSc2025 10 m class 100 (Artificializado) cells inside those COS residential patches on all 640 exclusions and a seeded sample of 2,000 inhabited controls. Verify the exact source-native label; fall back to COS or original representative point, with flags. Class 100 is not a building footprint or dwelling count and includes non-building artificial surfaces. This is a geometric proxy sensitivity only. Retain private readback-verified checkpoints after COS and connector stages.
- Compare 1/2/3 km connectors, preserving exact count and resident denominators, results by affected municipality, and controls. Do not select a new threshold automatically.
- Stabilization requires source-complete audit, reproducible routing QA (including edge direction and physical access), review of residual no-data and newly qualified cases, validation on controls and no silent changes in denominators. Only thereafter may point 6 be considered.

Code in public compute repository; data, QA and candidate outputs in private prerelease only. No canonical registry, data release, TdR or visual changes.

R2 — corrected a semantic preflight failure in R1 (run 52287377540). The verified native QML reports 100 - Artificializado, not a building-specific class. No release or recalculation from the failed run. Preserve stage checkpoints and final disposition separately.