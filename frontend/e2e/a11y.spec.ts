// WCAG 2.2 AA scan (axe-core) of every view: zero serious or critical violations.
import AxeBuilder from '@axe-core/playwright';
import { fileURLToPath } from 'node:url';
import type { Page } from '@playwright/test';
import { expect, expectModuleResult, kpiStrip, test } from './test';

const LEADS_CSV = fileURLToPath(new URL('./fixtures/leads.csv', import.meta.url));
const WCAG_TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];

/** Run axe and fail with a readable list when a serious or critical rule is broken. */
async function expectNoSeriousViolations(page: Page, label: string, include?: string) {
  let builder = new AxeBuilder({ page }).withTags(WCAG_TAGS);
  if (include) builder = builder.include(include);
  const { violations } = await builder.analyze();
  const serious = violations.filter((v) => v.impact === 'serious' || v.impact === 'critical');
  const report = serious.map(
    (v) =>
      `${v.id} (${v.impact}): ${v.help}\n` +
      v.nodes
        .slice(0, 4)
        .map((n) => `    ${n.target.join(' ')}  ${n.failureSummary?.split('\n')[1] ?? ''}`)
        .join('\n'),
  );
  expect(report, `${label}: serious or critical axe violations`).toEqual([]);
}

test('Traditional dashboard has no serious accessibility violations', async ({ page }) => {
  await page.goto('/');
  await expect(kpiStrip(page).locator('[data-kpi-id]')).toHaveCount(5);
  await expectNoSeriousViolations(page, 'Traditional');
});

test('Statistical Lens dashboard has no serious accessibility violations', async ({ page }) => {
  await page.goto('/?lens=statistical');
  await expect(kpiStrip(page).locator('[data-kpi-id]')).toHaveCount(5);
  await expect(page.locator('[data-lens-banner="aov-quarters"]')).toBeVisible();
  await expectNoSeriousViolations(page, 'Lens');
});

for (const studio of ['hypothesis', 'regression', 'timeseries', 'distribution', 'event_impact']) {
  test(`Stat Lab ${studio} studio has no serious accessibility violations`, async ({ page }) => {
    await page.goto('/?view=statlab');
    await page.getByTestId(`statlab-tab-${studio}`).click();
    await page.getByTestId(`${studio.replace('_', '-')}-run`).click();
    await expectModuleResult(page);
    await expectNoSeriousViolations(page, `Stat Lab ${studio}`);
  });
}

test('Explore (scan, What changed, Root cause) has no serious accessibility violations', async ({
  page,
}) => {
  await page.goto('/?view=explore');
  await expect(page.getByTestId('explore-n-tests')).toHaveText('33');
  await expectNoSeriousViolations(page, 'Explore');
});

test('Dashboard What-changed brief has no serious accessibility violations', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByText('What changed').first()).toBeVisible();
  await expect(kpiStrip(page).locator('[data-kpi-id]')).toHaveCount(5);
  await expectNoSeriousViolations(page, 'What changed', 'main');
});

test('Data overview has no serious accessibility violations', async ({ page }) => {
  await page.goto('/?view=data');
  await expect(page.getByRole('heading', { level: 1 }).first()).toBeVisible();
  await expectNoSeriousViolations(page, 'Data');
});

test('Open SQL Workbench has no serious accessibility violations', async ({ page }) => {
  await page.goto('/');
  await expect(kpiStrip(page).locator('[data-kpi-id]')).toHaveCount(5);
  await page.getByTestId('open-sql-workbench').click();
  await expect(page.getByTestId('sql-workbench-modal')).toBeVisible();
  await expect(page.getByTestId('sql-schema-panel').getByTestId('schema-object-vw_channel_funnel')).toBeVisible();
  // Run a query so the results grid (headers, resize handles) is scanned too.
  const editor = page.getByTestId('sql-codemirror-editor').locator('.cm-content');
  await editor.click();
  await page.keyboard.press('Control+A');
  await page.keyboard.type('SELECT channel, month, sessions FROM vw_channel_funnel LIMIT 20');
  await page.getByTestId('sql-run-button').click();
  await expect(page.getByTestId('sql-results-table')).toBeVisible();
  await expectNoSeriousViolations(page, 'Workbench', '[data-testid="sql-workbench-modal"]');
});

test('Explore Root cause tab has no serious accessibility violations', async ({ page }) => {
  await page.goto('/?view=explore');
  await page.getByTestId('explore-subtab-root-cause').click();
  await expect(page.getByTestId('root-cause-panel')).toBeVisible();
  await expect(page.getByText('Updating…')).toHaveCount(0);
  await expectNoSeriousViolations(page, 'Root cause', 'main');
});

test('Chart data table opens and has no serious accessibility violations', async ({ page }) => {
  await page.goto('/?lens=statistical');
  const card = page.locator('[data-chart-card="trend"]');
  await expect(card.getByRole('img').first()).toHaveAttribute('aria-label', /Chart/);
  await card.getByRole('button', { name: 'Show data table' }).click();
  await expect(card.getByRole('table')).toBeVisible();
  await expectNoSeriousViolations(page, 'Chart data table', '[data-chart-card="trend"]');
});

test('Open SQL Inspector has no serious accessibility violations', async ({ page }) => {
  await page.goto('/');
  await expect(kpiStrip(page).locator('[data-kpi-id]')).toHaveCount(5);
  await kpiStrip(page).getByRole('button', { name: 'View SQL' }).click();
  const inspector = page.getByRole('dialog', { name: /SQL Inspector/ });
  await expect(inspector).toBeVisible();
  await expectNoSeriousViolations(page, 'SQL Inspector', 'dialog[open]');
});

test('CSV upload dialog has no serious accessibility violations', async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('upload-csv-button').click();
  const dialog = page.getByTestId('csv-upload-modal');
  await expect(dialog).toBeVisible();
  await expectNoSeriousViolations(page, 'CSV upload', '[data-testid="csv-upload-modal"]');
});

test('Guided tour bar and a highlighted step have no serious accessibility violations', async ({
  page,
}) => {
  await page.goto('/');
  await page.getByTestId('tour-launcher').click();
  await expect(page.getByTestId('tour-status')).toHaveAttribute('data-status', 'ready');
  await expectNoSeriousViolations(page, 'Tour step 1');
});

test('Concept popover opens with the keyboard and has no serious accessibility violations', async ({
  page,
}) => {
  await page.goto('/?lens=statistical');
  await expect(page.locator('[data-lens-banner="aov-quarters"]')).toBeVisible();
  const term = page.locator('[data-term-id]').first();
  await term.focus();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('dialog').or(page.getByRole('tooltip')).first()).toBeVisible();
  await expectNoSeriousViolations(page, 'Concept popover');
});

test('Uploaded CSV overview (Traditional and Lens) has no serious accessibility violations', async ({
  page,
}) => {
  await page.goto('/');
  await page.getByTestId('upload-csv-button').click();
  await page.getByTestId('csv-file-input').setInputFiles(LEADS_CSV);
  await expect(page.getByTestId('overview-card-deal_value')).toBeVisible();
  await expectNoSeriousViolations(page, 'CSV overview (Traditional)');
  await page.getByTestId('lens-toggle-statistical').click();
  await expect(page.getByTestId('overview-check-count')).toBeVisible();
  await expectNoSeriousViolations(page, 'CSV overview (Lens)');
});
