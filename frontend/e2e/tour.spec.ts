// The guided tour on the seeded NovaCart data (docs/contracts/DATA_SPEC.md, traps T1-T6).
import type { Locator, Page } from '@playwright/test';
import { chartCard, expect, kpiCard, test } from './test';

// The tour scrolls each target into view; without animation its box settles at once.
test.use({ contextOptions: { reducedMotion: 'reduce' } });

const bar = (page: Page) => page.getByTestId('guided-tour-bar');

async function expectStep(page: Page, step: number, id: string) {
  await expect(bar(page)).toHaveAttribute('data-tour-step', id);
  await expect(page.getByTestId('tour-progress')).toHaveText(`Step ${step} of 5`);
  await expect(page.getByTestId('tour-status')).toHaveAttribute('data-status', 'ready');
  await expect(page).toHaveURL(new RegExp(`[?&]tour=1&tour_step=${step}(&|$)`));
}

/**
 * Assert that `target` is on screen, above the tour bar, and lit: the spotlight covers it
 * and stays inside `region`, the card the step is about.
 */
async function expectHighlighted(page: Page, target: Locator, region: Locator) {
  await expect(target).toBeInViewport({ ratio: 1 });
  await expect
    .poll(async () => {
      const [spot, lit, card, dock] = await Promise.all(
        [page.getByTestId('tour-spotlight'), target, region, bar(page)].map((item) =>
          item.boundingBox(),
        ),
      );
      if (!spot || !lit || !card || !dock) return 'not rendered';
      // The spotlight is drawn 6 px outside the box it follows; allow for rounding.
      if (!contains(spot, lit, 1)) return 'target outside the spotlight';
      if (!contains(card, spot, 8)) return 'spotlight outside the card';
      return lit.y + lit.height <= dock.y + 1 ? 'highlighted' : 'target under the tour bar';
    })
    .toBe('highlighted');
}

type Box = { x: number; y: number; width: number; height: number };

function contains(outer: Box, inner: Box, slack: number): boolean {
  return (
    inner.x >= outer.x - slack &&
    inner.y >= outer.y - slack &&
    inner.x + inner.width <= outer.x + outer.width + slack &&
    inner.y + inner.height <= outer.y + outer.height + slack
  );
}

async function expectTourClosed(page: Page) {
  await expect(bar(page)).toHaveCount(0);
  await expect(page.getByTestId('tour-spotlight')).toHaveCount(0);
  await expect(page).not.toHaveURL(/[?&]tour(_step)?=/);
  await expect(page.getByTestId('tour-launcher')).toBeVisible();
}

test('?tour=1 walks the five blindspots and the summary', async ({ page }) => {
  await page.goto('/?tour=1');
  const next = page.getByTestId('tour-next');

  await test.step('1: phantom crisis', async () => {
    await expectStep(page, 1, 'phantom-crisis');
    const card = kpiCard(page, 'conversion');
    await expectHighlighted(page, card, card);
    await expect(card).toContainText(/Inconclusive( \(down\))?\s*p = 0\.31/);
    await expect(bar(page)).toContainText('conversion down 5.5% month over month');
  });

  await test.step("2: Simpson's paradox", async () => {
    await next.click();
    await expectStep(page, 2, 'simpson-paradox');
    const card = chartCard(page, 'channel');
    const alert = card.locator('[data-lens-banner="simpson"]');
    await expectHighlighted(page, alert, card);
    await expect(alert).toContainText('Paid Social 11.8% → 25.6%');
    await expect(bar(page)).toContainText('rate effect +0.59 pp, mix effect −0.98 pp');
  });

  await test.step('3: small-sample mirage', async () => {
    await next.click();
    await expectStep(page, 3, 'small-sample-mirage');
    const card = chartCard(page, 'campaigns');
    const banner = card.locator('[data-lens-banner="campaigns"]');
    await expect(card.getByRole('button', { name: 'Funnel Plot' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    await expectHighlighted(page, banner, card);
    await expect(banner).toContainText('0 / 18 significant');
    await expect(bar(page)).toContainText('Alumni Pilot tops the raw leaderboard on only 18');
    await expect(bar(page)).toContainText('pulls it to 14.2%, rank 7');
  });

  await test.step('4: whale skew', async () => {
    await next.click();
    await expectStep(page, 4, 'whale-skew');
    const card = chartCard(page, 'aov');
    const banner = card.locator('[data-lens-banner="aov-quarters"]');
    await expect(card.getByTestId('aov-segment-retail')).toHaveAttribute('aria-pressed', 'true');
    await expectHighlighted(page, banner, card);
    await expect(banner).toContainText('Retail orders only (wholesale separated)');
    await expect(card).toContainText('Retail: Mean −5.5%');
    await expect(bar(page)).toContainText('mean order value moved +17.6%');
    await expect(bar(page)).toContainText('the median moved −4.0%');
    await expect(bar(page)).toContainText('6 wholesale orders');
  });

  await test.step('5: confounded promo', async () => {
    await next.click();
    await expectStep(page, 5, 'confounded-promo');
    const plot = page.getByTestId('regression-forest-plot');
    await expect(plot.locator('.js-plotly-plot')).toBeVisible();
    await expectHighlighted(page, plot.getByRole('heading'), plot);
    const promo = page.getByRole('row', { name: /^Promo \(SAVE20\)/ }).first();
    await expect(promo).toContainText('+6.466');
    await expect(promo).toContainText('-41.413');
    await expect(bar(page)).toContainText('+$6.47 net margin per order');
    await expect(bar(page)).toContainText('the estimate flips to −$41.41');
  });

  await test.step('summary', async () => {
    await next.click();
    await expect(bar(page)).toHaveAttribute('data-tour-step', 'summary');
    await expect(page.getByTestId('tour-progress')).toHaveText('Summary');
    await expect(page.getByTestId('tour-spotlight')).toHaveCount(0);
    await expect(bar(page)).toContainText('(+170 ms) around 2026-08-12');
    await expect(page.getByTestId('tour-summary-timeseries')).toBeVisible();
    await expect(page.getByTestId('tour-summary-csv')).toBeVisible();
    await page.getByTestId('tour-finish').click();
    await expectTourClosed(page);
  });
});

test('Back returns a step; Esc and Exit close the tour and drop tour=1', async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('tour-launcher').click();
  await expectStep(page, 1, 'phantom-crisis');
  await expect(page.getByTestId('tour-back')).toBeDisabled();

  await page.getByTestId('tour-next').click();
  await expectStep(page, 2, 'simpson-paradox');
  await page.getByTestId('tour-back').click();
  await expectStep(page, 1, 'phantom-crisis');
  const card = kpiCard(page, 'conversion');
  await expectHighlighted(page, card, card);

  await page.keyboard.press('Escape');
  await expectTourClosed(page);
  await expect(page.getByTestId('tour-launcher')).toBeFocused();

  await page.getByTestId('tour-launcher').click();
  await expectStep(page, 1, 'phantom-crisis');
  await page.getByTestId('tour-exit').click();
  await expectTourClosed(page);
});

test('the summary offers a CSV upload and leaves the tour', async ({ page }) => {
  await page.goto('/?tour=1&tour_step=summary');
  await page.getByTestId('tour-summary-csv').click();

  await expect(page.getByTestId('csv-upload-modal')).toBeVisible();
  await expect(bar(page)).toHaveCount(0);
  await expect(page).not.toHaveURL(/[?&]tour(_step)?=/);
});
