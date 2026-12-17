import { sourceModuleInventory } from "./fixtures/modules";
import { expect, test } from "@playwright/test";

const BASE_URL = process.env.WEB_BASE_URL || "http://127.0.0.1:3300";

const surfaces = [
  ["Chat", "/chat"],
  ["Reading", "/learning/reading"],
  ["Mastery", "/learning/mastery"],
  ["Settings", "/settings"],
  ["Knowledge", "/knowledge-bases"],
  ["Co-Writer", "/co-writer"],
] as const;

const themes = ["snow", "light", "dark", "glass"] as const;
const languages = ["en", "zh"] as const;
const viewports = [
  ["mobile", { width: 390, height: 844 }],
  // A 1440 px desktop at 200% browser zoom exposes roughly 720 CSS pixels.
  ["desktop-200pct", { width: 720, height: 500 }],
  ["tablet", { width: 820, height: 1180 }],
  ["desktop", { width: 1440, height: 1000 }],
] as const;

for (const theme of themes) {
  for (const language of languages) {
    for (const [viewportName, viewport] of viewports) {
      test(`${theme}/${language}/${viewportName} keeps all primary surfaces usable`, async ({
        browser,
      }) => {
        const context = await browser.newContext({
          viewport,
          reducedMotion: "reduce",
        });
        await context.addInitScript(
          ({ selectedTheme, selectedLanguage }) => {
            localStorage.setItem("deeptutor-theme", selectedTheme);
            localStorage.setItem("deeptutor-language", selectedLanguage);
          },
          { selectedTheme: theme, selectedLanguage: language },
        );
        await context.route(url => url.pathname === "/api/modules", route => route.fulfill({ json: sourceModuleInventory }));
        // Settings rehydrates from the server, overriding localStorage. Isolate
        // each worker's preferences without writing to the shared backend.
        await context.route(
          (url) => url.pathname === "/api/settings",
          async (route) => {
            if (route.request().method() !== "GET") return route.continue();
            const preferences = { theme, language, response_language: language };
            if (!process.env.DEEPTUTOR_API_BASE_URL) {
              // Also support the browser-only audit without a running API.
              return route.fulfill({ json: { ui: preferences } });
            }
            const response = await route.fetch();
            expect(response.ok()).toBe(true);
            const settings = await response.json();
            expect(settings.ui.language).toEqual(expect.any(String));
            return route.fulfill({
              response,
              json: { ...settings, ui: { ...settings.ui, ...preferences } },
            });
          },
        );
        const page = await context.newPage();

        for (const [surface, path] of surfaces) {
          await test.step(surface, async () => {
            await page.goto(`${BASE_URL}${path}`, {
              waitUntil: "domcontentloaded",
            });
            await expect(page.locator("body")).toBeVisible();
            const general = page.locator('[data-settings-page="general"]');
            const languageSelect = general.getByRole("combobox").first();
            if (path === "/settings") {
              // The entry page redirects client-side and briefly removes its controls.
              await expect(page).toHaveURL(/\/settings\/general(?:\?|$)/);
              await expect(general).toBeVisible();
              // The fieldset mounts around a loading skeleton. Its external
              // Back button is already visible while the form still has no tab stop.
              await expect(languageSelect).toBeVisible();
              await expect(languageSelect).toBeEnabled();
              await expect(languageSelect).toHaveValue(language);
            }
            const controls = page.locator(
              'a[href]:visible, button:visible:enabled, input:visible:enabled, textarea:visible:enabled, select:visible:enabled, [tabindex="0"]:visible',
            );
            await expect(controls.first()).toBeVisible();
            await expect(page.locator("html")).toHaveAttribute("lang", language);

            const rootClasses = await page
              .locator("html")
              .getAttribute("class");
            if (theme === "snow") expect(rootClasses).toContain("theme-snow");
            if (theme === "dark") expect(rootClasses).toContain("dark");
            if (theme === "glass") {
              expect(rootClasses).toContain("dark");
              expect(rootClasses).toContain("theme-glass");
            }
            if (theme === "light") {
              expect(rootClasses || "").not.toMatch(
                /\bdark\b|\btheme-snow\b|\btheme-glass\b/,
              );
            }

            const layout = await page.evaluate(() => ({
              viewport: window.innerWidth,
              documentWidth: document.documentElement.scrollWidth,
              populatedPasswords: Array.from(
                document.querySelectorAll<HTMLInputElement>(
                  'input[type="password"]',
                ),
              ).filter((input) => input.value.length > 0).length,
              text: document.body.innerText,
            }));
            expect(
              layout.documentWidth,
              `${surface} overflows at ${theme}/${language}/${viewportName}`,
            ).toBeLessThanOrEqual(layout.viewport + 1);
            expect(layout.populatedPasswords).toBe(0);
            expect(layout.text).not.toMatch(
              /\bsk-[A-Za-z0-9_-]{20,}\b|\bBearer\s+[A-Za-z0-9._-]{20,}/,
            );

            await page.keyboard.press("Tab");
            await expect(page.locator(":focus")).toBeVisible();
            expect(await page.evaluate(() => document.activeElement?.tagName)).not.toBe("BODY");
            if (path === "/settings") {
              // A fresh page starts with Back and the navigation. A section
              // redirect can focus the content directly. Traverse at most one
              // pass through the visible controls, without clicking or forcing focus.
              const tabStops = await controls.count();
              for (let tab = 1; tab < tabStops; tab++) {
                if (await languageSelect.evaluate(el => el === document.activeElement)) break;
                await page.keyboard.press("Tab");
                await expect(page.locator(":focus")).toBeVisible();
              }
              await expect(languageSelect).toBeFocused();
              await page.keyboard.press("Tab");
              await expect(general.getByRole("combobox").nth(1)).toBeFocused();
              await page.keyboard.press("Shift+Tab");
              await expect(languageSelect).toBeFocused();
            }
          });
        }

        await context.unrouteAll({ behavior: "wait" });
        await context.close();
      });
    }
  }
}
