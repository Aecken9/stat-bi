// The dashboard on the seeded NovaCart data (docs/contracts/DATA_SPEC.md), Nov vs Oct 2026.
import type { components } from '../src/api/types';
import { expect, expectModuleResult, kpiCard, kpiStrip, test } from './test';

type KpisResponse = components['schemas']['KpisResponse'];

const BLINDSPOT_IDS = [
  'bs-changepoint',
  'bs-confounding',
  'bs-multiple-testing',
  'bs-phantom-crisis',
  'bs-simpson',
  'bs-small-sample',
  'bs-whale-skew',
];

test('loads in Traditional BI with the KPI strip', async ({ page }) => {
  await page.goto('/');

  await expect(page.getByTestId('lens-toggle-traditional')).toHaveAttribute('aria-pressed', 'true');
  await expect(kpiStrip(page).locator('[data-kpi-id]')).toHaveCount(5);

  const conversion = kpiCard(page, 'conversion');
  await expect(conversion).toContainText('12.28%');
  await expect(conversion).toContainText('Prev: 12.99%');
  await expect(conversion).toContainText('−5.5%'); // U+2212 minus (LANGUAGE.md)
  await expect(conversion).toContainText('Point est.');
  await expect(conversion).not.toContainText('Noise');
  // The audit has arrived, and Traditional BI still shows none of it.
  await expect(page.getByRole('button', { name: /^Inspect Audit SQL/ })).toBeEnabled();
  await expect(page.locator('[data-blindspot-id]')).toHaveCount(0);
});

test('the Statistical Lens calls the conversion drop inconclusive', async ({ page }) => {
  await page.goto('/');
  await expect(kpiCard(page, 'conversion')).toContainText('12.28%');

  const lensKpis = page.waitForResponse(
    (response) =>
      response.url().endsWith('/api/dashboard/kpis') &&
      response.request().postDataJSON().lens === 'statistical',
  );
  await page.getByTestId('lens-toggle-statistical').click();

  const body = (await (await lensKpis).json()) as KpisResponse;
  const kpi = body.kpis.find((item) => item.id === 'conversion');
  expect(kpi?.delta_pct).toBeCloseTo(-5.47, 2);
  // Wave 5 pin 2: a verdict on the change, clustered by customer (L-KPI).
  expect(kpi?.verdict?.state).toBe('inconclusive');
  expect(kpi?.verdict?.p_value).toBeCloseTo(0.3126, 3);

  const conversion = kpiCard(page, 'conversion');
  await expect(conversion).toContainText('95% CI');
  await expect(conversion).toContainText(/Inconclusive( \(down\))?\s*p = 0\.31/);
  await expect(conversion).not.toContainText('Noise');
});

test('the blindspot audit lists all seven blindspots', async ({ page }) => {
  await page.goto('/?lens=statistical');

  const blindspots = page.locator('[data-blindspot-id]');
  await expect(blindspots).toHaveCount(BLINDSPOT_IDS.length);
  const ids = await blindspots.evaluateAll((items) =>
    items.map((item) => item.getAttribute('data-blindspot-id')),
  );
  expect(ids.sort()).toEqual(BLINDSPOT_IDS);
  await expect(page.getByRole('button', { name: /^Dashboard/ })).toContainText('7');
});

test('Investigate hands the phantom crisis to the Stat Lab', async ({ page }) => {
  await page.goto('/?lens=statistical');

  await kpiStrip(page)
    .locator('[data-blindspot-id="bs-phantom-crisis"]')
    .getByRole('button', { name: 'Investigate in Stat Lab' })
    .click();

  await expect(page.getByTestId('statlab-preset-banner')).toContainText('2026-10, 2026-11');
  await expect(page.getByTestId('statlab-tab-hypothesis')).toHaveAttribute('aria-selected', 'true');
  const panel = await expectModuleResult(page);
  await expect(panel).toContainText('Inconclusive');
  await expect(panel).toContainText('Before/after (not randomized)');
  await expect(panel).toContainText(/p = 0\.31\d/);
  await expect(panel).toContainText(/[−-]5\.5%/);
  await expect(panel).not.toContainText('Achieved power');
});

test('the SQL Inspector shows the query on a governed view', async ({ page }) => {
  await page.goto('/');

  // The button stays disabled until the KPIs and their SQL trace have arrived.
  await kpiStrip(page).getByRole('button', { name: 'View SQL' }).click();

  const inspector = page.getByRole('dialog', { name: 'SQL Inspector · KPI Summary' });
  await expect(inspector.locator('pre').filter({ hasText: /FROM\s+vw_\w+/ }).first()).toBeVisible();
  await inspector.getByRole('button', { name: 'Close SQL Inspector' }).click();
  await expect(inspector).toBeHidden();
});
