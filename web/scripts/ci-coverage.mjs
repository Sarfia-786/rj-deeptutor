import { strict as assert } from 'node:assert'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const read = file => JSON.parse(readFileSync(join(process.env.CI_REPORTS, file), 'utf8'))
const coverage = read('coverage-summary.json')
const results = read('vitest-results.json')
assert.ok(results.numTotalTests > 0, 'Vitest found no tests')
assert.equal(results.numPassedTests, results.numTotalTests, 'Skipped or failed Vitest cases')
for (const modulePath of [
  'billing/BillingPanel.tsx',
  'billing/UsageMeter.tsx',
  'billing/UpgradeDialog.tsx',
  'billing/PersonalProviders.tsx',
  'billing/ReferralRewards.tsx',
  'billing/events.ts',
  'shares/PublicLinksPanel.tsx',
  'shares/PublishStudyLink.tsx',
]) {
  const entry = Object.keys(coverage).find(path => path.endsWith('/features/' + modulePath))
  assert.ok(entry && coverage[entry].lines.covered > 0, 'Uncovered module ' + modulePath)
}
for (const [metric, floor] of Object.entries({ lines: 90, branches: 75, functions: 80, statements: 88 })) {
  const actual = coverage.total[metric].pct
  console.log('Billing and sharing', metric, actual, 'minimum', floor)
  assert.ok(actual >= floor, 'Coverage below minimum for ' + metric)
}
