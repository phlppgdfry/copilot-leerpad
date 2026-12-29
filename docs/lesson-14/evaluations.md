# Lesson 14: Evaluation and local benchmark

## Weighted scorecard

The six dimensions and weights are the Lesson 14 rubric. Scores are subjective
reviewer judgments informed by the cited automated results and independent
reports; they are not themselves automated measurements.

| Dimension | Weight | Score (0–5) | Weighted points | Evidence/status |
|---|---:|---:|---:|---|
| Functional correctness | 25% | 5 | 25 | 156 tests pass; existing CLI/API implementation is unchanged. |
| MCP protocol compliance | 20% | 5 | 20 | Official SDK stdio subprocess test covers discovery, bounded schemas, calls, resources, prompts, and errors. |
| Security and permission discipline | 20% | 4 | 16 | Stdio-only; no shell/filesystem/network tools or credentials; limits and untrusted-input handling reviewed. Live host permission behavior remains untested. |
| Reliability and failure handling | 15% | 4 | 12 | Numeric and protocol failures are tested; only Python 3.14.10/macOS arm64 has local execution evidence. |
| Integration and documentation quality | 10% | 4 | 8 | Package/configuration, architecture, security, and usage docs exist; live Copilot discovery/invocation is not tested. |
| Reproducibility and maintainability | 10% | 4 | 8 | SDK exact pin, package build, validators, benchmark, and recorded commands; remote CI and other Python versions remain pending. |
| **Total** | **100%** |  | **89/100** | Subjective score; technical verdict remains **CONDITIONAL PASS** while required remote/host evidence is missing. |

Calculation:

```text
sum(score / 5 * weight)
```

Automated evidence includes test counts, validator/build outcomes, and local
benchmark measurements in `test-evidence.md`. The 0–5 ratings above are
reviewer judgments, not automated scores. Missing CI or live-host evidence is
not interpreted as a pass.

## 100-call local performance smoke benchmark

Run from the repository root with the installed project and SDK:

```bash
python scripts/benchmark_mcp.py
```

The script makes exactly 100 sequential, deterministic additions through the
official MCP client and a real local stdio subprocess. It verifies every
structured result and reports total, mean, median, and maximum call latency.
This measures one local environment and is not a service-level objective or
a comparison to other transports.

Recorded run: `python scripts/benchmark_mcp.py`, macOS arm64, Python 3.14.10,
MCP SDK 2.4.1.

```json
{
  "calls": 100,
  "max_milliseconds": 39.10883329808712,
  "mean_milliseconds": 1.3476503500714898,
  "median_milliseconds": 0.8600414730608463,
  "total_seconds": 0.13476503500714898
}
```

All 100 result objects matched the deterministic expected values. This is a
single local smoke measurement, not a performance guarantee.
