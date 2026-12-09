// Wave 6 L-VIZ: sparklines, trend metric picker & expected-range, small multiples,
// Channel Economics, global comparison mode, and cross-filtering with Undo filter.
import { chartCard, expect, kpiCard, test } from './test';

test('KPI sparklines, trend metric picker, expected-range band, and small multiples work', async ({
  page,
}) => {
  await page.goto('/?lens=statistical');

  // Every KPI tile renders a monthly sparkline.
  for (const id of ['sessions', 'conversion', 'revenue', 'aov', 'net_margin']) {
    await expect(kpiCard(page, id).getByTestId(`kpi-sparkline-${id}`)).toBeVisible();
  }

  // Trend card shows expected-range legend + details and switches metric to Revenue.
  const trend = chartCard(page, 'trend');
  await expect(trend.getByTestId('trend-expected-range-legend')).toBeVisible();
  await expect(trend.getByTestId('trend-expected-range-details')).toContainText('k = 3–6');

  const revenueTrend = page.waitForResponse(
    (res) =>
      res.url().endsWith('/api/dashboard/chart/trend') &&
      res.request().postDataJSON()?.options?.metric === 'revenue',
  );
  await trend.getByTestId('trend-metric-select').selectOption('revenue');
  await revenueTrend;
  await expect(trend.getByTestId('trend-expected-range-legend')).toContainText(
    'per-day normalized',
  );

  // Small multiples by device render desktop, mobile, and tablet facets.
  const splitRes = page.waitForResponse(
    (res) =>
      res.url().endsWith('/api/dashboard/chart/trend') &&
      res.request().postDataJSON()?.options?.split_by === 'device',
  );
  await trend.getByTestId('trend-split-device').click();
  await splitRes;
  await expect(trend.getByTestId('trend-small-multiples')).toBeVisible();
  await expect(trend.getByTestId('small-multiple-mobile')).toBeVisible();
  await expect(trend.getByTestId('small-multiple-desktop')).toBeVisible();
  await expect(trend.getByTestId('small-multiple-tablet')).toBeVisible();
});

test('click cross-filtering pushes onto the undo stack and Undo filter restores prior filters', async ({
  page,
}) => {
  await page.goto('/?lens=statistical');

  // Verify live NovaCart Channel Economics numbers before filtering (3 sig figs on cards).
  const econ = page.getByTestId('channel-economics-card');
  await expect(econ).toBeVisible();
  await expect(econ.getByTestId('economics-paid-summary')).toContainText('$12.2');
  await expect(econ.getByTestId('economics-paid-summary')).toContainText('10.7×');
  const paidSocialRow = econ.getByTestId('economics-row-Paid Social');
  await expect(paidSocialRow).toContainText('$22.3');
  await expect(paidSocialRow).toContainText('5.59×');
  await expect(paidSocialRow).toContainText('$3.31');

  // 1. Click Paid Social row to cross-filter channels -> Undo filter appears.
  await expect(page.getByTestId('filter-undo')).toHaveCount(0);
  await paidSocialRow.click();
  await expect(page.getByTestId('filter-channels')).toContainText('Paid Social');
  await expect(page.getByTestId('filter-undo')).toBeVisible();

  // 2. Open small multiples by device and click mobile to stack a second cross-filter.
  const trend = chartCard(page, 'trend');
  await trend.getByTestId('trend-split-device').click();
  await expect(trend.getByTestId('small-multiple-filter-mobile')).toBeVisible();
  await trend.getByTestId('small-multiple-filter-mobile').click();
  await expect(page.getByTestId('filter-devices')).toContainText('Mobile');
  // Device filter hides ad spend on Channel Economics per spend-scope rule.
  await expect(econ.getByTestId('economics-spend-note')).toContainText('hide spend');

  // 3. First Undo restores Device: All while keeping Channel: Paid Social.
  await page.getByTestId('filter-undo').click();
  await expect(page.getByTestId('filter-devices')).toContainText('All');
  await expect(page.getByTestId('filter-channels')).toContainText('Paid Social');

  // 4. Second Undo restores Channel: All and hides the Undo chip.
  await page.getByTestId('filter-undo').click();
  await expect(page.getByTestId('filter-channels')).toContainText('All');
  await expect(page.getByTestId('filter-undo')).toHaveCount(0);
});

test('brushing the trend sets the date range and Undo filter restores it', async ({ page }) => {
  await page.goto('/?lens=statistical');
  const trend = chartCard(page, 'trend');
  const plot = trend.locator('.js-plotly-plot').first();
  await expect(plot).toBeVisible();
  await expect(trend.getByTestId('trend-expected-range-legend')).toBeVisible();
  await expect(page.getByTestId('filter-undo')).toHaveCount(0);
  const from = page.getByTestId('filter-date-from');
  const to = page.getByTestId('filter-date-to');
  await expect(from).toHaveValue(/^\d{4}-\d{2}-\d{2}$/);
  const fromBefore = await from.inputValue();
  const toBefore = await to.inputValue();

  // Drag horizontally across the middle of the plot area (Plotly's selectdirection is 'h').
  const layer = plot.locator('.nsewdrag').first();
  await layer.scrollIntoViewIfNeeded();
  const box = await layer.boundingBox();
  if (!box) throw new Error('trend drag layer has no box');
  const y = box.y + box.height / 2;
  await page.mouse.move(box.x + box.width * 0.4, y);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * 0.55, y, { steps: 8 });
  await page.mouse.move(box.x + box.width * 0.7, y, { steps: 8 });
  await page.mouse.up();

  // The brush becomes whole calendar months on the global date range, with an Undo chip.
  await expect(from).not.toHaveValue(fromBefore);
  await expect(from).toHaveValue(/^\d{4}-\d{2}-01$/);
  const toValue = await to.inputValue();
  expect(toValue).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  const lastDay = new Date(
    Date.UTC(Number(toValue.slice(0, 4)), Number(toValue.slice(5, 7)), 0),
  ).getUTCDate();
  expect(Number(toValue.slice(8, 10))).toBe(lastDay);
  await expect(page.getByTestId('filter-undo')).toBeVisible();

  await page.getByTestId('filter-undo').click();
  await expect(from).toHaveValue(fromBefore);
  await expect(to).toHaveValue(toBefore);
  await expect(page.getByTestId('filter-undo')).toHaveCount(0);
});

test('re-clicking the only selected channel undoes that click; a manual edit clears Undo', async ({
  page,
}) => {
  await page.goto('/?lens=statistical');
  const econ = page.getByTestId('channel-economics-card');
  const paidSocialRow = econ.getByTestId('economics-row-Paid Social');
  const emailRow = econ.getByTestId('economics-row-Email');
  await expect(paidSocialRow).toBeVisible();

  await paidSocialRow.click();
  await expect(page.getByTestId('filter-channels')).toContainText('Paid Social');
  await expect(page.getByTestId('filter-undo')).toBeVisible();

  // Re-clicking the sole active channel pops the stack: all channels, no Undo chip.
  await paidSocialRow.click();
  await expect(page.getByTestId('filter-channels')).toContainText('All');
  await expect(page.getByTestId('filter-undo')).toHaveCount(0);

  // A hand-made multi-select: clicks toggle a value within it instead of replacing it.
  await page.getByTestId('filter-channels').click();
  await page.getByRole('dialog', { name: 'Filter by Channel' }).getByLabel('Paid Social').check();
  await page.getByRole('dialog', { name: 'Filter by Channel' }).getByLabel('Email').check();
  await page.keyboard.press('Escape');
  await expect(page.getByTestId('filter-channels')).toContainText('Paid Social +1');
  await expect(page.getByTestId('filter-undo')).toHaveCount(0);
  await expect(emailRow).toBeVisible();

  await paidSocialRow.click();
  await expect(page.getByTestId('filter-channels')).toContainText('Email');
  await expect(page.getByTestId('filter-channels')).not.toContainText('+1');
  await expect(page.getByTestId('filter-undo')).toBeVisible();

  // Editing a filter by hand starts afresh: Undo no longer applies.
  await page.getByTestId('filter-date-from').fill('2026-03-01');
  await expect(page.getByTestId('filter-undo')).toHaveCount(0);
});

test('global comparison mode QoQ updates KPIs, Revenue Bridge, and Channel Economics', async ({
  page,
}) => {
  await page.goto('/?lens=statistical');
  await expect(page.getByTestId('kpi-window')).toContainText('Nov 2026 vs Oct 2026');

  const qoqKpis = page.waitForResponse(
    (res) =>
      res.url().endsWith('/api/dashboard/kpis') &&
      res.request().postDataJSON()?.comparison_mode === 'qoq',
  );
  await page.getByTestId('comparison-mode-qoq').click();
  await qoqKpis;

  await expect(page.getByTestId('kpi-window')).toContainText('2026-Q3 vs 2026-Q2');
  await expect(page.getByTestId('bridge-window')).toContainText('2026-Q3 vs 2026-Q2');
  await expect(page.getByTestId('economics-window')).toContainText('2026-Q3 vs 2026-Q2');
});
