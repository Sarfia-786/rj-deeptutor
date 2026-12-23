// Production HTTP, UI and access-control checks against scripts/ci/serve_fixture.py.
import assert from 'node:assert/strict'
import { createHmac } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { chromium } from 'playwright'

const { student, teacher, learner, inviter, admin, license } = JSON.parse(
  readFileSync(join(process.env.DEEPTUTOR_HOME, 'accounts.json'), 'utf8')
)
const origin = process.env.WEB_BASE_URL
let phase = 'check signed-out access'
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/)
async function api(user, method, path, data, status = 200) {
  const headers = { 'Content-Type': 'application/json' }
  if (user) headers.Cookie = 'dt_token=' + user.token
  const res = await fetch(origin + '/api/' + path, {
    method,
    headers,
    body: data && JSON.stringify(data),
    redirect: 'manual',
    signal: AbortSignal.timeout(15000),
  })
  assert.equal(res.status, status, method + ' ' + path.split('/')[0] + ' returned ' + res.status)
  return res
}
const get = async (user, path) => (await api(user, 'GET', path)).json()
const post = async (user, path, data, status) =>
  (await api(user, 'POST', path, data, status)).json()
const tier = async user => (await get(user, 'billing/me')).effective_tier

async function webhook(type, id, object, corrupt = false) {
  const stamp = Math.floor(Date.now() / 1000)
  const body = JSON.stringify({ type, id, created: stamp, data: { object } }, null, 2)
  const signature = createHmac('sha256', process.env.DEEPTUTOR_STRIPE_WEBHOOK_SECRET)
    .update(String(stamp) + '.' + body)
    .digest('hex')
  const response = await fetch(origin + '/api/billing/webhooks/stripe', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'stripe-signature': 't=' + stamp + ',v1=' + signature,
    },
    body: corrupt ? body + ' ' : body,
    signal: AbortSignal.timeout(15000),
  })
  assert.equal(response.status, corrupt ? 400 : 200)
}

async function checkout(page) {
  await api(null, 'GET', 'billing/me', undefined, 401)
  phase = 'load billing plans'
  await page.goto('/settings/billing', { waitUntil: 'domcontentloaded' })
  const buy = page.getByRole('button', { name: /Choose Pro/i }).first()
  await buy.waitFor()
  const plans = await page.getByRole('table').filter({ hasText: 'Compare plans' }).innerText()
  for (const text of ['Free', 'Pro', 'Team', '$19', '$49']) assert.ok(plans.includes(text))
  await page.locator('progress').nth(1).waitFor()
  assert.ok((await page.locator('progress').count()) >= 2)
  for (const [path, body, status, code, title] of [
    [
      'billing/entitlements/check',
      { feature: 'team_workspaces' },
      402,
      'plan_upgrade_required',
      'Upgrade your plan',
    ],
    [
      'sessions/turns',
      {
        content: 'verify quota',
        llm_selection: { profile_id: student.profile, model_id: 'primary' },
      },
      429,
      'quota_exceeded',
      'Plan limit reached',
    ],
  ]) {
    phase = 'verify ' + code + ' response'
    const result = await page.evaluate(
      async ([path, body]) => {
        const response = await fetch('/api/' + path, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        })
        return { status: response.status, error: await response.json() }
      },
      [path, body]
    )
    assert.equal(result.status, status)
    assert.equal(result.error.code, code)
    if (status === 429) {
      assert.match(result.error.reset_at, /T00:00:00Z$/)
      assert.equal(result.error.upgrade_url, '/settings/billing')
    }
    const dialog = page.getByRole('dialog', { name: title })
    phase = 'focus ' + code + ' dialog'
    await dialog.waitFor()
    // Modal focuses its first control on the next animation frame. Sending
    // Escape before focus enters it dispatches the key to the page body.
    await dialog.locator(':focus').waitFor()
    phase = 'dismiss ' + code + ' dialog'
    await page.keyboard.press('Escape')
    await dialog.waitFor({ state: 'hidden' })
  }
  console.log('Passed plan comparison, live meters, upgrade and quota dialogs')
  phase = 'navigate to checkout'
  await buy.click()
  await page.waitForURL('https://checkout.example.invalid/authorize')
  phase = 'verify signed webhook and replay'
  const completed = [
    'checkout.session.completed',
    'event_checkout',
    {
      mode: 'subscription',
      customer: 'cust_fixture',
      subscription: 'sub_fixture',
      client_reference_id: student.uid,
    },
  ]
  await webhook(...completed, true)
  assert.equal(await tier(student), 'free')
  await Promise.all(Array.from({ length: 4 }, () => webhook(...completed)))
  assert.equal(await tier(student), 'pro')
  assert.equal(await tier(learner), 'free')
  phase = 'navigate to subscription management'
  await post(student, 'billing/checkout', { tier: 'team' }, 409)
  await page.goto('/settings/billing', { waitUntil: 'domcontentloaded' })
  await page
    .getByRole('button', { name: /Manage subscription/i })
    .first()
    .click()
  await page.waitForURL('https://portal.example.invalid/manage')
  phase = 'verify subscription lifecycle'
  const update = {
    id: 'sub_fixture',
    customer: 'cust_fixture',
    metadata: { deeptutor_user_id: student.uid },
    items: {
      data: [
        {
          price: { id: 'fixture_team' },
          current_period_end: Math.floor(Date.now() / 1000) + 86400,
        },
      ],
    },
    status: 'active',
  }
  await webhook('customer.subscription.updated', 'event_upgrade', update)
  assert.equal(await tier(student), 'team')
  await webhook('customer.subscription.deleted', 'event_cancel', { ...update, status: 'canceled' })
  await webhook(...completed)
  assert.equal(await tier(student), 'free')
  console.log('Passed checkout, signature rejection, concurrent replay, portal and downgrade')
}

async function accounts() {
  const code = (await get(inviter, 'billing/referral')).code
  for (let i = 0; i < 2; i++) await post(learner, 'billing/referral/redeem', { code })
  for (const user of [learner, inviter])
    assert.equal((await get(user, 'billing/usage')).turns.limit, 30)
  const root =
    'team-workspaces/' + (await post(teacher, 'team-workspaces', { name: 'Science' }, 201)).id
  const invite = await post(teacher, root + '/invites', { role: 'member' }, 201)
  await post(teacher, root + '/invites', {}, 402)
  await post(learner, 'team-workspaces/join', { token: invite.invite_url.split('#')[1] })
  await get(learner, root)
  await api(learner, 'PATCH', root, { name: 'Denied' }, 403)
  await api(teacher, 'DELETE', root + '/members/' + learner.uid, undefined, 204)
  await api(learner, 'GET', root, undefined, 404)
  const provider = 'settings/byok/openai'
  const keys = { model: 'large', economy_model: 'small', keys: ['synthetic-a', 'synthetic-b'] }
  await api(student, 'PUT', provider, keys, 402)
  const saved = await api(teacher, 'PUT', provider, keys)
  assert.ok(!(await saved.text()).includes('synthetic-'))
  console.log('Passed referral credits, seat limits, membership removal and key redaction')
  const activation = 'billing/license/activate'
  await post(student, activation, { license_key: license }, 400)
  await post(learner, activation, { license_key: license.slice(0, -6) + 'zzzzzz' }, 400)
  await post(learner, activation, { license_key: license })
  assert.equal((await get(learner, 'billing/me')).limits.max_team_seats, 6)
  const path = 'billing/users/' + learner.uid + '/plan'
  const cancel = { tier: 'team', status: 'canceled' }
  await api(student, 'PUT', path, cancel, 403)
  await api(admin, 'PUT', path, cancel)
  assert.equal(await tier(learner), 'free')
  assert.equal((await get(learner, 'billing/me')).limits.max_team_seats, 1)
  console.log('Passed offline license issuance, tampering, user binding and cancellation')
}

async function sharing(browser) {
  const source = { source: 'notebooks', key: teacher.book }
  for (const format of ['csv', 'tsv', 'apkg', 'pdf', 'docx']) {
    const path = 'exports/notebooks/' + teacher.book + '?format=' + format
    await api(student, 'GET', path, undefined, 402)
    const file = await api(teacher, 'GET', path)
    assert.ok((await file.arrayBuffer()).byteLength > 15)
  }
  const preview = await post(teacher, 'share-links/preview', source)
  assert.doesNotMatch(JSON.stringify(preview), /private-fixture|private note|private prompt/)
  const { token } = await post(
    teacher,
    'share-links',
    { ...source, fingerprint: preview.fingerprint },
    201
  )
  const publicPage = await browser.newPage()
  const url = origin + '/share/' + token
  const response = await publicPage.goto(url)
  assert.equal(response.status(), 200)
  await publicPage.getByText('Water crosses a membrane.', { exact: false }).first().waitFor()
  await publicPage.locator('a[href="/register"]').waitFor()
  assert.ok(await publicPage.locator('meta[property="og:title"]').count())
  assert.doesNotMatch(await publicPage.content(), /private-fixture|private note|private prompt/)
  await api(learner, 'DELETE', 'share-links/' + token, undefined, 404)
  await api(teacher, 'DELETE', 'share-links/' + token, undefined, 204)
  await api(null, 'GET', 'shares/' + token, undefined, 404)
  assert.equal((await publicPage.goto(url)).status(), 404)
  console.log('Passed five exports, public metadata, sanitization and revocation')
}

const browser = await chromium.launch({ executablePath: process.env.CI_CHROMIUM_EXECUTABLE })
try {
  const ctx = await browser.newContext({ baseURL: origin, locale: 'en-US' })
  await ctx.addCookies([{ name: 'dt_token', value: student.token, url: origin }])
  await ctx.route('**/*', route => {
    const url = new URL(route.request().url())
    if (url.origin === origin) return route.continue()
    if (['checkout.example.invalid', 'portal.example.invalid'].includes(url.hostname))
      return route.fulfill({ contentType: 'text/html', body: 'Stripe fixture' })
    return route.abort()
  })
  const errors = []
  ctx.on('weberror', event => errors.push(event.error().name))
  phase = 'verify installed R42 workspace catalog and navigation'
  await api(null, 'GET', 'v2/r42/catalog', undefined, 401)
  const catalog = await get(student, 'v2/r42/catalog')
  assert.deepEqual(catalog.features, [])
  assert.equal(catalog.tenant, 'personal:' + student.uid)
  const workspace = await ctx.newPage()
  await workspace.goto('/r42-batch-1', { waitUntil: 'domcontentloaded' })
  for (let i = 1; i <= 16; i++) {
    const nav = workspace.getByRole('navigation', { name: 'R42', exact: true })
    if (i > 1) await nav.getByRole('link', { name: String(i), exact: true }).click()
    await workspace.getByRole('heading', { name: 'R42 · Workspace ' + i, exact: true }).waitFor()
    await workspace.getByText('No features enabled in this workspace.', {exact:true}).waitFor()
    assert.equal(await nav.locator('[aria-current="page"]').innerText(), String(i))
    assert.equal(await workspace.locator('input[type="password"]').count(), 0)
  }
  await workspace.close()
  await checkout(await ctx.newPage())
  phase = 'verify accounts and licenses'
  await accounts()
  phase = 'verify exports and public shares'
  await sharing(browser)
  assert.deepEqual(errors, [])
} catch (error) {
  // Keep signed payloads, cookies and one-time links out of check annotations.
  if (process.env.GITHUB_ACTIONS) console.error('::error::Account verification failed during ' + phase)
  throw error
} finally {
  await browser.close()
}
