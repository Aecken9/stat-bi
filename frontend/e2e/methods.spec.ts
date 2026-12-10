// Methods validation page (L-VALIDATE): it renders the committed simulation results.
import AxeBuilder from '@axe-core/playwright';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { expect, kpiStrip, test } from './test';

interface Check {
  id: string;
  module: string;
  role: 'guarantee' | 'contrast';
  pass: boolean;
  verdict: 'pass' | 'borderline' | 'fail';
  curve?: string;
}
interface Results {
  summary: {
    guarantees: number;
    guarantees_passed: number;
    guarantees_borderline: number;
    checks: number;
  };
  checks: Check[];
}

const results: Results = JSON.parse(
  readFileSync(
    fileURLToPath(new URL('../src/methods/validation-results.json', import.meta.url)),
    'utf8',
  ),
);

const slug = (name: string) =>
  name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-|-$/g, '');

test('Methods page shows every module with its simulation results', async ({ page }) => {
  await page.goto('/');
  await expect(kpiStrip(page).locator('[data-kpi-id]')).toHaveCount(5);

  await page.getByRole('button', { name: /^Methods/ }).click();
  const view = page.getByTestId('methods-view');
  await expect(view).toBeVisible();
  await expect(view.getByRole('heading', { name: 'Methods validation', level: 1 })).toBeVisible();
  // Neither the dashboard header nor its title applies to this page.
  await expect(page.getByRole('heading', { name: 'Executive BI Dashboard' })).toHaveCount(0);
  // The dashboard it replaced is gone while the page is open.
  await expect(kpiStrip(page)).toHaveCount(0);

  // The headline count is the committed one.
  const { guarantees, guarantees_passed: passed, guarantees_borderline: edge } = results.summary;
  await expect(page.getByTestId('methods-summary-count')).toHaveText(
    `${passed - edge} of ${guarantees} checks within target · ${edge} borderline · ${guarantees - passed} outside`,
  );

  // Every module has its own section and one row (and one status pill) per check.
  const modules = [...new Set(results.checks.map((c) => c.module))];
  expect(modules.length).toBeGreaterThanOrEqual(8);
  for (const name of modules) {
    const section = page.getByTestId(`methods-module-${slug(name)}`);
    await expect(section, name).toBeVisible();
    await expect(section.getByRole('heading', { name, level: 2 })).toBeVisible();
    const expected = results.checks.filter((c) => c.module === name).length;
    await expect(section.locator('tbody tr'), name).toHaveCount(expected);
    await expect(section.locator('[data-status]'), name).toHaveCount(expected);
  }

  // A failing guarantee is marked as outside target, never hidden.
  const failing = results.checks.filter((c) => c.role === 'guarantee' && !c.pass);
  await expect(view.locator('[data-status="fail"]')).toHaveCount(failing.length);
  for (const check of failing) {
    await expect(view.locator(`[data-check-id="${check.id}"] [data-status="fail"]`)).toBeVisible();
  }

  // Borderline rows are labelled as such, not counted as within target.
  const borderline = results.checks.filter((c) => c.verdict === 'borderline');
  await expect(view.locator('[data-status="borderline"]')).toHaveCount(borderline.length);

  // In-page links move within the page; they must not leave it.
  await view.locator(`a[href="#methods-${slug(modules[modules.length - 1])}"]`).click();
  await expect(page.getByTestId(`methods-module-${slug(modules[modules.length - 1])}`)).toBeInViewport();
  if (failing.length > 0) {
    await view.locator(`a[href="#check-${failing[0].id}"]`).click();
    await expect(view.locator(`[data-check-id="${failing[0].id}"]`)).toBeInViewport();
  }

  // Power curves render as Plotly charts, one per named curve.
  const curves = new Set(results.checks.filter((c) => c.curve).map((c) => c.curve));
  await expect(page.getByTestId('power-curves').locator('.js-plotly-plot')).toHaveCount(
    curves.size,
  );
});

test('leaving the Methods page returns to the dashboard, still on the Traditional lens', async ({
  page,
}) => {
  await page.goto('/');
  await expect(kpiStrip(page).locator('[data-kpi-id]')).toHaveCount(5);
  await page.getByRole('button', { name: /^Methods/ }).click();
  await expect(page.getByTestId('methods-view')).toBeVisible();

  await page.getByRole('button', { name: /^Dashboard/ }).click();
  await expect(page.getByTestId('methods-view')).toHaveCount(0);
  await expect(kpiStrip(page).locator('[data-kpi-id]')).toHaveCount(5);
  await expect(page.getByRole('button', { name: /^Dashboard/ })).toHaveAttribute(
    'aria-current',
    'page',
  );
});

test('Methods page has no serious accessibility violations', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: /^Methods/ }).click();
  await expect(page.getByTestId('power-curves').locator('.js-plotly-plot').first()).toBeVisible();
  const { violations } = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
    .analyze();
  const serious = violations.filter((v) => v.impact === 'serious' || v.impact === 'critical');
  expect(
    serious.map((v) => `${v.id}: ${v.nodes.slice(0, 4).map((n) => n.target.join(' '))}`),
  ).toEqual([]);
});

test('starting the guided tour leaves the Methods page for the step it points at', async ({
  page,
}) => {
  await page.goto('/');
  await page.getByTestId('tour-launcher').click();
  await expect(page.getByTestId('guided-tour-bar')).toBeVisible();
  await page.getByRole('button', { name: /^Methods/ }).click();
  await expect(page.getByTestId('methods-view')).toBeVisible();

  await page.getByTestId('guided-tour-bar').getByRole('button', { name: /next/i }).click();
  await expect(page.getByTestId('methods-view')).toHaveCount(0);
});
