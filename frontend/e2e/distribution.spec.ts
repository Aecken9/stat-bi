// Wave 5 Distribution studio and Order value card (docs/stats-audit.md §4.4, D8, D13).
import { chartCard, expect, expectModuleResult, test } from './test';

test('Order value card replaces Exclude top 1% with All / Retail / Wholesale segments', async ({
  page,
}) => {
  await page.goto('/?lens=statistical');

  const card = chartCard(page, 'aov');
  const banner = card.locator('[data-lens-banner="aov-quarters"]');
  await expect(banner).toBeVisible();

  // "Exclude top 1%" is gone; All / Retail / Wholesale segment control is present.
  await expect(card.getByRole('switch')).toHaveCount(0);
  await expect(card.getByTestId('aov-segment-all')).toHaveAttribute('aria-pressed', 'true');
  await expect(banner).toContainText('6 wholesale orders included');
  await expect(banner).toContainText('driven by a few orders');
  await expect(banner).toContainText(
    'The mean is what adds up to revenue; the median is the typical order.',
  );
  // Comparison window and evidence badge appear once (in ChartCardShell, not duplicated in the banner).
  await expect(card.locator('[data-comparison-window="aov"]')).toBeVisible();
  await expect(card.locator('[data-evidence-level="descriptive"]')).toHaveCount(1);
  await expect(card.locator('[data-evidence-level="descriptive"]')).toBeVisible();
  await expect(banner.locator('[data-evidence-level]')).toHaveCount(0);
  await expect(card).toContainText('Mean +17.6% · Median −4.0%');

  // Switch to Retail: separates wholesale, flips mean delta negative, sets aside whale callout.
  await card.getByTestId('aov-segment-retail').click();
  await expect(card.getByTestId('aov-segment-retail')).toHaveAttribute('aria-pressed', 'true');
  await expect(banner).toContainText('Retail orders only (wholesale separated)');
  await expect(card).toContainText('Retail: Mean −5.5% · Median −4.0%');
  await expect(card.getByTestId('callout-set-aside-aov')).toContainText(
    'Wholesale callout set aside: viewing retail orders only',
  );

  // SQL Inspector reflects the segment filter.
  await card.getByRole('button', { name: 'View SQL' }).click();
  const inspector = page.getByRole('dialog', { name: /SQL Inspector/ });
  await expect(inspector.locator('pre').filter({ hasText: /is_wholesale/ }).first()).toBeVisible();
  await inspector.getByRole('button', { name: 'Close SQL Inspector' }).click();

  // Switch to Wholesale: isolates the 6 Q3 wholesale orders.
  await card.getByTestId('aov-segment-wholesale').click();
  await expect(card.getByTestId('aov-segment-wholesale')).toHaveAttribute('aria-pressed', 'true');
  await expect(banner).toContainText('6 wholesale orders');
  await expect(card).toContainText('Wholesale (2026-Q3): 6 orders');

  // Switch to Promo LTV (on All orders): evidence badge appears once in ChartCardShell as adjusted_association.
  await card.getByTestId('aov-segment-all').click();
  await expect(card.getByTestId('aov-segment-all')).toHaveAttribute('aria-pressed', 'true');
  await card.getByRole('button', { name: 'Promo LTV' }).click();
  const promoBanner = card.locator('[data-lens-banner="aov-promo"]');
  await expect(promoBanner).toBeVisible();
  await expect(card.locator('[data-evidence-level]')).toHaveCount(1);
  await expect(card.locator('[data-evidence-level="adjusted_association"]')).toHaveCount(1);
  await expect(promoBanner.locator('[data-evidence-level]')).toHaveCount(0);
});

test('Distribution studio shows medcouple fences, log-normal Q-Q, concentration, and segments', async ({
  page,
}) => {
  await page.goto('/?view=statlab');
  await page.getByTestId('statlab-tab-distribution').click();
  await page.getByTestId('distribution-run').click();

  const panel = await expectModuleResult(page);

  // Default state: All segment, Log-normal Q-Q for positive revenue, descriptive evidence.
  await expect(panel.getByTestId('distribution-segment-all')).toHaveAttribute(
    'aria-pressed',
    'true',
  );
  await expect(panel.getByTestId('distribution-qq-lognormal')).toHaveAttribute(
    'aria-pressed',
    'true',
  );
  await expect(panel).toContainText(
    'The mean is what adds up to revenue; the median is the typical order.',
  );

  // Skewness and excess kurtosis to 3 significant figures with "driven by a few orders".
  await expect(panel.getByTestId('distribution-skew-value')).toContainText('31.5');
  await expect(panel.getByTestId('distribution-skew-badge')).toContainText(
    'Driven by a few orders',
  );
  await expect(panel.getByTestId('distribution-kurtosis-value')).toContainText('1,160');

  // Medcouple-adjusted fence flags 86 vs 533 classic 1.5x IQR.
  await expect(panel.getByTestId('distribution-flagged-count')).toContainText('86');
  await expect(panel.getByTestId('distribution-fence-comparison')).toContainText('86');
  await expect(panel.getByTestId('distribution-fence-comparison')).toContainText('533');

  // Concentration & Lorenz + Top-tail robustness check.
  await expect(panel.getByTestId('distribution-top-01-share')).toContainText('6.02%');
  await expect(panel.getByTestId('distribution-concentration-card')).toContainText('Lorenz');
  await expect(panel.getByTestId('distribution-tail-sensitivity-card')).toContainText(
    'Robustness check',
  );

  // Log-normal Q-Q does not clip points; switching to Normal Q-Q annotates clipped whales.
  await expect(panel.getByTestId('distribution-qq-clipped-banner')).toHaveCount(0);
  await panel.getByTestId('distribution-qq-normal').click();
  await expectModuleResult(page);
  await expect(panel.getByTestId('distribution-qq-clipped-banner')).toContainText('6');

  // Segment switch to Retail drops skew from 31.5 to 2.18 and removes "Driven by a few orders".
  await panel.getByTestId('distribution-segment-retail').click();
  await expectModuleResult(page);
  await expect(panel.getByTestId('distribution-skew-value')).toContainText('2.18');
  await expect(panel.getByTestId('distribution-skew-badge')).toContainText('Right-skewed');
  await expect(panel.getByTestId('distribution-skew-badge')).not.toContainText(
    'Driven by a few orders',
  );

  // Segment switch to Wholesale isolates the 6 wholesale orders.
  await panel.getByTestId('distribution-segment-wholesale').click();
  await expectModuleResult(page);
  await expect(panel.getByTestId('distribution-active-segment')).toContainText('Wholesale');
});
