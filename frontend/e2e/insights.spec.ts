// Wave 6 insight engine: Explore scan, What-changed brief, Root Cause, session budget
// (docs/stats-audit.md §2, §6; API.md Wave 6 pin 2).
import { expect, test } from './test';

test('Explore scan surfaces the planted signals, labels each scope and is honest about FDR', async ({
  page,
}) => {
  await page.goto('/?view=explore');
  await expect(page.getByTestId('explore-n-tests')).toHaveText('33');
  await expect(page.getByTestId('explore-n-significant')).toHaveText('4');
  await expect(page.getByTestId('explore-small-cells')).toHaveText('1');

  // Planted signals clear the one global BH-FDR pass.
  const latency = page.getByTestId('explore-finding-exp-changepoint-mobile-latency');
  await expect(latency).toHaveAttribute('data-fdr-significant', 'true');
  await expect(latency).toContainText('+169 ms');
  await expect(latency).toContainText('Whole date range');
  const mix = page.getByTestId('explore-finding-exp-ratemix-channel');
  await expect(mix).toHaveAttribute('data-fdr-significant', 'true');
  await expect(mix).toContainText('Paid Social');
  await expect(mix.getByTestId('explore-scope-exp-ratemix-channel')).toHaveText(
    'Window: 2026-Q3 vs 2026-Q2',
  );
  await expect(
    page.getByTestId('explore-scope-exp-confounding-promo'),
  ).toHaveText('Whole date range');

  // Dollar figures are worded as associations.
  await expect(page.getByTestId('explore-finding-exp-confounding-promo')).toContainText(
    'Associated with',
  );

  // A raw "clear" result that does not survive BH-FDR is not shown as a clear change.
  const aov = page.getByTestId('explore-finding-exp-segment-aov-window');
  await expect(aov).toHaveAttribute('data-fdr-significant', 'false');
  await expect(aov).toContainText('Did not clear BH-FDR');
  await expect(aov.locator('[data-verdict-state="clear_change"]')).toHaveCount(0);

  // The small cell is flagged and adjusted.
  await expect(page.locator('[data-small-cell="true"]').first()).toContainText('Small cell');

  // Studio handoff opens the Event Impact studio on the dated step.
  await page.getByTestId('explore-open-studio-exp-changepoint-mobile-latency').click();
  await expect(page.getByTestId('event-impact-date')).toHaveValue('2026-08-12');

  // Every finding carries its SQL.
  await page.goto('/?view=explore');
  await page
    .getByTestId('explore-finding-exp-ratemix-channel')
    .getByRole('button', { name: 'View SQL' })
    .click();
  const inspector = page.getByRole('dialog', { name: /SQL Inspector/ });
  await expect(inspector.locator('pre').first()).toBeVisible();
});

test('What changed brief stays inside the comparison window and follows MoM / QoQ', async ({
  page,
}) => {
  await page.goto('/');
  const brief = page.getByTestId('what-changed-brief');
  await expect(brief.getByTestId('what-changed-window')).toHaveText('Nov 2026 vs Oct 2026');
  await expect(brief.getByTestId('what-changed-headline')).toContainText('Nov 2026 vs Oct 2026');
  await expect(page.locator('[data-testid^="what-changed-card-"]')).toHaveCount(3);
  // No finding in a Nov-vs-Oct brief mentions another window.
  await expect(brief).not.toContainText('2026-Q3');
  await expect(page.getByTestId('what-changed-card-1')).toContainText('Associated with');

  await brief.getByTestId('what-changed-mode-qoq').click();
  await expect(brief.getByTestId('what-changed-window')).toHaveText('2026-Q3 vs 2026-Q2');
  await expect(brief).not.toContainText('Nov 2026');

  await brief.getByRole('button', { name: 'View SQL' }).first().click();
  const inspector = page.getByRole('dialog', { name: /SQL Inspector/ });
  await expect(inspector.locator('pre').first()).toBeVisible();
});

test('Root Cause flags the Q3 Paid Social Simpson reversal', async ({ page }) => {
  await page.goto('/?view=explore');
  await page.getByTestId('explore-subtab-root-cause').click();
  const channel = page.getByTestId('root-cause-dim-channel');
  await expect(channel).toBeVisible();
  await expect(page.getByTestId('root-cause-simpson-channel')).toBeVisible();
  await expect(channel).toContainText('+0.589 pp');
  await expect(channel).toContainText('−0.982 pp');
  for (const dim of ['device', 'region', 'tier']) {
    await expect(page.getByTestId(`root-cause-dim-${dim}`)).toBeVisible();
  }
});

test('Session budget pill counts the scan, opens the audit trail and resets with a log', async ({
  page,
}) => {
  await page.goto('/?view=explore');
  await expect(page.getByTestId('explore-n-tests')).toHaveText('33');

  const pill = page.getByTestId('session-budget-pill');
  await expect(pill).toContainText('33 tests this session · FDR-adjusted');

  await pill.click();
  const drawer = page.getByTestId('session-budget-drawer');
  await expect(drawer.getByTestId('budget-n-tests')).toHaveText('33');
  // Explore findings that share a SQL trace stay separate rows in the ledger.
  await expect(drawer.locator('[data-testid^="budget-row-"]').first()).toBeVisible();
  expect(await drawer.locator('[data-testid^="budget-row-"]').count()).toBeGreaterThan(1);

  await drawer.getByTestId('budget-inspect-sql-audit').click();
  const inspector = page.getByRole('dialog', { name: /SQL Inspector/ });
  await expect(inspector.locator('pre').first()).toBeVisible();
  await inspector.getByRole('button', { name: 'Close SQL Inspector' }).click();

  // Reset is explicit, and it is logged (the audit-trail button closes the drawer first).
  await pill.click();
  await drawer.getByTestId('budget-reset-session').click();
  await expect(drawer.getByTestId('budget-n-tests')).toHaveText('0');
  await expect(drawer.getByTestId('budget-reset-log')).toBeVisible();
  await expect(pill).toContainText('0 tests this session · FDR-adjusted');
});
