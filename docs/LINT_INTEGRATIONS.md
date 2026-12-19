# Run TypeWright lint in development

Use the [lint contract](LINT.md) to choose a project directory and fail
level. The examples below check a project at `examples/support_triage`.
For a single project at the repository root use `.` instead.

## Block a commit with pre-commit

Install [pre-commit](https://pre-commit.com/) with Python 3.11 or later.
In the consuming repository, put the following in `.pre-commit-config.yaml`.
Replace the revision with a reviewed commit that includes
[the hook](../.pre-commit-hooks.yaml).

```yaml
repos:
  - repo: https://github.com/Jev-Engineering/TypeWright
    rev: "<full commit SHA containing the hook>"
    hooks:
      - id: typewright-lint
        args: [examples/support_triage]
```

Run `pre-commit install` and then `pre-commit run typewright-lint --all-files`.
The first installation downloads the tool and its base dependencies. The
hook runs offline on each commit. It checks the whole project once, including
related splits, even when a staged change only deletes a file. Pre-commit
temporarily sets aside unstaged edits to tracked files. Directory discovery
can still see untracked files in that project.

To test, add `unsupported_key: true` at the top level of a valid
`usecase.yaml` in a disposable project, stage it and try a commit. D002
should block the commit. Remove the extra key and stage the correction.
To fail on warnings as well, use
`args: [examples/support_triage, --fail-level, warning]`.

## Annotate pull requests

Use [the complete GitHub Actions workflow](../.github/workflows/lint.yml)
as a starting point. In a consuming repository, change the installation
step to install a reviewed TypeWright revision, for example
`python -m pip install 'git+https://github.com/Jev-Engineering/TypeWright.git@FULL_COMMIT_SHA'`.
Change the project path and give each analysis a stable, unique category.
Run from the checkout root so SARIF locations match files in the diff.

```sh
python -m typewright lint examples/support_triage --format sarif \
  --out "$RUNNER_TEMP/typewright.sarif"
```

The workflow runs on pull requests and pushes to `main`. The read-only
lint job preserves the exit code. It passes a report to the publish job
on exit 0 or 1, so a failing lint check still gets annotations. A usage
or load error (exit 2) produces no upload. Fork pull requests run lint
only. The separate publish job has `security-events: write` and uses
`github/codeql-action/upload-sarif` to submit findings to
[GitHub code scanning](https://docs.github.com/en/code-security/how-tos/find-and-fix-code-vulnerabilities/integrate-with-existing-tools/upload-sarif-file).
The repository needs code scanning support. Review file names and metadata
before enabling report sharing in your own project.

Check the workflow run and the pull request diff for findings on changed
lines. To test on a disposable branch, add an empty object (`{}`) as
`examples/support_triage/invalid.s1.json` and expect A001 at line 1.
Remove the file and verify the next run passes. Record the run URL and
the actual annotation when reporting verification.

In TypeWright this workflow checks one shipped project as a code scanning
example. The test matrix in `ci.yml` stays separate. The full `examples/`
tree mixes independent projects with intentionally invalid contract fixtures,
so it cannot be treated as one lint project.

## Associate local schemas in an editor

Run `typewright schema --out schemas` at the workspace root in a consuming
project. TypeWright already includes [the flat declaration schema](../schemas/usecase.schema.json)
and [the hierarchy schema](../schemas/hierarchy-source.schema.json). Keep
schema associations in editor settings so the source contract stays unchanged.

### VS Code

Install [Red Hat YAML](https://github.com/redhat-developer/vscode-yaml#using-yamlschemas).
Use its YAML associations and the [built-in JSON settings](https://code.visualstudio.com/docs/languages/json#_mapping-to-a-schema-in-the-workspace)
in `.vscode/settings.json` in a single-folder workspace.

```json
{
  "yaml.schemas": {
    "./schemas/usecase.schema.json": ["**/usecase.yaml", "**/usecase.yml"]
  },
  "json.schemas": [
    {"fileMatch": ["**/flat_source.json", "**/usecase.json"], "url": "./schemas/usecase.schema.json"},
    {"fileMatch": ["**/source.json"], "url": "./schemas/hierarchy-source.schema.json"}
  ]
}
```

### Neovim

Install `yaml-language-server` and `vscode-langservers-extracted` with their
executables on `PATH`. Start Neovim from the workspace root. Load this Lua
configuration before opening a source document.

```lua
local root = vim.uv.cwd()
local flat = vim.uri_from_fname(root .. '/schemas/usecase.schema.json')
local graph = vim.uri_from_fname(root .. '/schemas/hierarchy-source.schema.json')
vim.lsp.config('typewright_yaml', {
  root_dir = root, cmd = { 'yaml-language-server', '--stdio' }, filetypes = { 'yaml' },
  settings = { yaml = { schemaStore = { enable = false }, validate = true,
    schemas = { [flat] = { '**/usecase.yaml', '**/usecase.yml' } } } },
})
vim.lsp.config('typewright_json', {
  root_dir = root, cmd = { 'vscode-json-language-server', '--stdio' }, filetypes = { 'json' },
  settings = { json = { validate = { enable = true }, schemas = {
    { fileMatch = { '**/flat_source.json' }, url = flat },
    { fileMatch = { '**/source.json' }, url = graph },
  } } },
})
vim.lsp.enable({ 'typewright_yaml', 'typewright_json' })
```

To verify the associations, add an unknown top-level key to a valid YAML
declaration and JSON graph. The editor should flag both keys and clear
the diagnostics after undo. These checks were verified in Neovim 0.12.6
with `yaml-language-server` 2.0.0 and `vscode-langservers-extracted` 4.10.0.
Run lint for semantic, graph and cross-file checks that schemas cannot express.
