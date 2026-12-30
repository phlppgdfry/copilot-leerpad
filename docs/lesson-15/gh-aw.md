# GitHub Agentic Workflows (gh-aw)

## Integration status

The local Python workflow engine is independent of gh-aw. In the target
checkout, `gh --version` reported `2.106.0`; `gh extension list` listed only
`gh codeql`; and `gh aw --help` exited with status 1 after printing the
official installation instruction:

```text
gh extension install github/gh-aw
```

That installation was not run because it changes the user's global GitHub CLI
extension state and was not authorized. As a result, this repository contains
no gh-aw workflow source or generated lock file, and gh-aw compilation,
workflow validation, and Actions execution are **NOT TESTED**. Do not interpret
the local Python engine or its tests as evidence that a GitHub-hosted agent
workflow ran.

## Verified workflow model

The official gh-aw documentation describes a Markdown workflow with a YAML
frontmatter block. The compiler generates a required GitHub Actions
`.lock.yml`; the source Markdown and generated lock file are both committed.
The documented local validation commands include:

```bash
gh aw compile --strict
gh aw lint
```

Compilation validates and generates workflow files; it does not, by itself,
dispatch a run. `gh aw run` can execute a workflow and was not invoked.

The official engine reference currently lists GitHub Copilot (default), Claude
Code, OpenAI Codex, Gemini CLI (deprecated), Pi, and Agy (experimental).
Engine, authentication, and model availability depend on configuration and
account policy.

## Permissions and safety

The documented security design gives the agent read-only GitHub permissions by
default. Writes, when configured, are requested as structured SafeOutputs and
processed in separate permission-controlled jobs. SafeOutputs are not
automatically a human approval mechanism; configured authorization and
repository policy still determine whether a request executes.

Important configuration detail for a future read-only workflow: the current
Safe Outputs reference says `create-issue` is enabled with a conservative
default when `safe-outputs` is omitted (or only system types are configured).
A read-only workflow must explicitly disable it, for example:

```yaml
safe-outputs:
  create-issue: false
```

Any future workflow should grant only the read permissions and tools it needs,
keep issue/PR text as untrusted data rather than instructions, bound execution,
and be locally compiled and linted before use. Never add write SafeOutputs or
dispatch an Actions run without separate authorization.

The official security guidance also treats custom executable workflow steps,
setup steps, action pins, credentials, and runner configuration as trusted
surfaces that require review. A read-only `GITHUB_TOKEN` does not constrain
other credentials or privileged custom steps.

## Runtime cost and quotas

Official gh-aw cost documentation separates GitHub Actions compute minutes
(billed per job) from model inference charges (billed by the configured
provider). It documents default guardrails of a 20-minute agentic step, a
60-minute agent job, a 10-minute detection job, 1,000 AI Credits per workflow
run, and 5,000 AI Credits per workflow over a 24-hour window. These can be
overridden by workflow frontmatter or applicable GitHub Actions variables;
organization policy may also affect effective values. AI Credit estimates are
best-effort and may not equal the provider's actual bill. GitHub Actions and
provider account quotas were not inspected for this repository.

## References

- [GitHub Agentic Workflows quickstart](https://github.github.com/gh-aw/setup/quick-start/)
- [Official frontmatter reference](https://github.github.com/gh-aw/reference/frontmatter/)
- [Security architecture](https://github.github.com/gh-aw/introduction/architecture/)
- [GitHub permissions](https://github.github.com/gh-aw/reference/permissions/)
- [Safe Outputs](https://github.github.com/gh-aw/reference/safe-outputs/)
- [AI engines](https://github.github.com/gh-aw/reference/engines/)
- [Cost management](https://github.github.com/gh-aw/reference/cost-management/)

## Reproducible setup after authorization

After the owner approves a global CLI extension installation, install the
official extension using the command printed by `gh aw --help`. Then, for any
authored workflow, review the Markdown source and generated lock diff, run
`gh aw compile --strict` and `gh aw lint`, and inspect the resulting
permissions, tools, safe outputs, triggers, and time/credit limits. Keep
workflow dispatch as a separate, explicitly authorized action.
