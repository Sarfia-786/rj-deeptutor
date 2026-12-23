// Exercise the actual named controls, signed session and database in the disposable account fixture.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { chromium } from "playwright";

const url = process.env.WEB_BASE_URL;
assert.match(url, /^http:\/\/127\.0\.0\.1:\d+$/);
const { student } = JSON.parse(readFileSync(join(process.env.DEEPTUTOR_HOME, "accounts.json"), "utf8"));
const browser = await chromium.launch({ executablePath: process.env.CI_CHROMIUM_EXECUTABLE || undefined });
try {
  const ctx = await browser.newContext({ baseURL: url, locale: "en-US" });
  await ctx.addCookies([{ name: "dt_token", value: student.token, url }]);
  await ctx.route("**/*", route => new URL(route.request().url()).origin === url ? route.continue() : route.abort());
  const page = await ctx.newPage();
  page.setDefaultTimeout(20000);
  const click = name => page.getByRole("button", { name, exact: true }).click();
  const feature = page.getByRole("combobox", { name: "Feature", exact: true });
  async function submit(button, code) {
    const [res] = await Promise.all([
      page.waitForResponse(res => res.request().method() === "POST" && res.url().includes("/api/v2/rj_deeptutor/")),
      click(button),
    ]);
    assert.equal(res.status(), code);
    return res.json();
  }
  async function fill(scope, data) {
    for (const [key, value] of Object.entries(data)) {
      const title = key.replaceAll("_", " ").replace(/\b\w/g, c => c.toUpperCase());
      if (Array.isArray(value)) {
        const group = scope.getByRole("group", { name: new RegExp("^" + title + "( \\*)?$") });
        for (const [index, row] of value.entries()) {
          await group.getByRole("button", { name: "Add " + title, exact: true }).click();
          const item = group.locator(":scope > div").nth(index);
          if (typeof row === "object") await fill(item, row);
          else await item.locator("input").fill(String(row));
        }
      } else {
        const field = scope.getByLabel(new RegExp("^" + title + "( \\*)?$"));
        if (await field.evaluate(el => el.tagName) === "SELECT") await field.selectOption(String(value));
        else await field.fill(String(value));
      }
    }
  }
  for (const key of process.env.R42_ENABLED_FEATURES.split(",")) {
    const id = key.slice(-3).toLowerCase();
    const flow = JSON.parse(readFileSync(join("..", "tests", "r42_isolated", id + ".flow.json"), "utf8"));
    console.log("Checking", key, flow.operation);
    await page.goto("/r42-batch-" + Math.ceil(Number(id.slice(1)) / 5));
    await feature.selectOption(key);
    await page.getByRole("heading", { name: new RegExp("^" + key) }).waitFor();
    await page.getByText("No records yet.", { exact: true }).waitFor();
    await fill(page.locator("form"), flow.create);
    const created = await submit("Create record", 201);
    assert.equal(created.tenant_id, "personal:" + student.uid);
    await click("Edit or run");
    await page.locator("#r42-operation").selectOption(flow.operation);
    await fill(page.locator("form"), flow.fields);
    const result = await submit("Run operation", 200);
    assert.equal(result.resource_id, created.resource_id);
    assert.deepEqual(flow.check.split(".").reduce((obj, k) => obj[k], result), flow.expected);
    const output = page.locator("section [role=status] pre");
    assert.deepEqual(JSON.parse(await output.innerText()), result);
    await page.reload();
    await feature.selectOption(key);
    await page.locator("span").filter({ hasText: created.resource_id }).filter({ hasText: "· v" + result.version }).waitFor();
    console.log("Passed", key, "including reload");
  }
} finally {
  await browser.close();
}
