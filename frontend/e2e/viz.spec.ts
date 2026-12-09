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
