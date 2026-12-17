import type { Register } from 'claude-code'

const TOOL = 'lint_openapi'
const RULESET = '.vacuum.yaml'
const DOCUMENT = 'openapi.json'
const SEVERITIES = ['error', 'warning', 'info', 'hint']

type VacuumResult = {
  code: string
  path?: (string | number)[]
  message: string
  severity: number
  range: { start: { line: number } }
}

// A JSON pointer into the document; the empty pointer is the whole document.
const pointer = (path: (string | number)[] = []): string =>
  path.map(part => `/${String(part).replaceAll('~', '~0').replaceAll('/', '~1')}`).join('')

const describe = (result: VacuumResult): string =>
  `  line ${result.range.start.line + 1}, ${pointer(result.path) || 'the document'}: ${result.message}`

const report = (results: VacuumResult[]): string => {
  if (results.length === 0) return `vacuum found nothing in ${DOCUMENT} under ${RULESET}.`
  const byRule = new Map<string, VacuumResult[]>()
  for (const result of results) byRule.set(result.code, [...(byRule.get(result.code) ?? []), result])
  const sections = [...byRule].map(([rule, found]) => {
    const severity = SEVERITIES[found[0]?.severity ?? -1] ?? 'unknown severity'
    return [`${rule} (${severity}, ${found.length}):`, ...found.map(describe)].join('\n')
  })
  return [`vacuum found ${results.length} results in ${DOCUMENT} under ${RULESET}.`, ...sections].join('\n\n')
}

export const register: Register = on => {
  on('session.start', ($, e, next) =>
    $.tool
      .register({
        name: TOOL,
        title: 'Lint OpenAPI',
        description:
          `Lints the exported ${DOCUMENT} with vacuum under the project's ruleset (${RULESET}) and ` +
          'returns each result grouped by rule, with its line, JSON pointer and message. ' +
          'A result is a lint rule of thumb, not a project rule: judge it against the API Design ' +
          'section of docs/DESIGN.md before acting on it.',
        inputSchema: { type: 'object', properties: {}, additionalProperties: false },
        isReadOnly: true,
        isConcurrencySafe: true,
        searchHint: 'openapi lint vacuum schema contract',
        whenToUse: `After ${DOCUMENT} is re-exported, or when reviewing the API contract.`,
      })
      .then(() => next(e)),
  )

  // Answered at tool.call, not tool.run, because Claude Code 2.1.309 has no tool.run event.
  on('tool.call', { tool: 'mcp__vacuum__lint_openapi' }, async $ => {
    // The plugin sits at .claude/skills/vacuum in the project it lints.
    const cwd = `${$.plugin.root}/../../..`
    // -n none keeps lint findings from failing the run, so a non-zero exit means vacuum itself failed.
    const argv = ['vacuum', 'lint', '-r', RULESET, '--format', 'json', '-b', '-n', 'none', '--no-update-check', DOCUMENT]
    let ran
    try {
      ran = await $.process.run(argv, { cwd })
    } catch (error) {
      return { deny: `vacuum couldn't run; check it's installed and on PATH (${String(error)}).` }
    }
    if (ran.exitCode !== 0) {
      return { deny: `vacuum exited with ${ran.exitCode}: ${ran.stderr.trim() || ran.stdout.trim()}` }
    }
    let results: VacuumResult[]
    try {
      results = JSON.parse(ran.stdout) as VacuumResult[]
    } catch {
      return { deny: `vacuum's output wasn't JSON: ${ran.stdout.slice(0, 500)}` }
    }
    return { result: report(results) }
  }).catch(() => ({ deny: 'The vacuum plugin failed while linting.' }))
}
