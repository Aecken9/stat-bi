// Wave 6 Event Impact studio (docs/stats-audit.md §6; API.md Wave 6 pin 3).
import { expect, expectModuleResult, test } from './test';

test('Event Impact studio estimates the Aug 12 mobile latency step against desktop', async ({
  page,
}) => {
  await page.goto('/?view=statlab');
  await page.getByTestId('statlab-tab-event_impact').click();

  // Pre-filled with the NovaCart default preset.
  await expect(page.getByTestId('event-impact-metric')).toHaveValue('checkout_latency_ms');
  await expect(page.getByTestId('event-impact-date')).toHaveValue('2026-08-12');
  await expect(page.getByTestId('event-impact-treated')).toHaveValue('mobile');
  await expect(page.getByTestId('event-impact-control')).toHaveValue('desktop');

  await page.getByTestId('event-impact-run').click();
  const panel = await expectModuleResult(page);

  await expect(panel.getByTestId('event-impact-att')).toContainText('+172 ms');
  await expect(panel.getByTestId('event-impact-att')).toContainText('+165 ms to +178 ms');
  await expect(panel.getByTestId('event-impact-pretrend-badge')).toContainText(
    'Parallel pre-trends',
  );
  await expect(panel.locator('[data-evidence-level="quasi_experimental"]').first()).toBeVisible();
  await expect(panel.getByTestId('event-impact-dollar')).toContainText('Not estimated');
  await expect(panel.getByTestId('event-impact-did-cell')).toHaveText('+172 ms');
  await expect(panel.getByTestId('event-impact-event-study').locator('.main-svg').first()).toBeVisible();
  await expect(
    panel.getByTestId('event-impact-parallel-trends').locator('.main-svg').first(),
  ).toBeVisible();

  // The SQL Inspector shows the parameterized arm query.
  await panel.getByRole('button', { name: 'View SQL' }).click();
  const inspector = page.getByRole('dialog', { name: /SQL Inspector/ });
  await expect(inspector.locator('pre').filter({ hasText: /device IN \(\?, \?\)/ }).first()).toBeVisible();
  await inspector.getByRole('button', { name: 'Close SQL Inspector' }).click();

  // Conversion carries revenue at stake.
  await page.getByTestId('event-impact-metric').selectOption('converted');
  await page.getByTestId('event-impact-run').click();
  await expect(panel.getByTestId('event-impact-dollar')).toContainText('$', { timeout: 15_000 });
  await expect(panel.getByTestId('event-impact-dollar')).not.toContainText('Not estimated');
});

test('Event Impact rejects identical treated and control arms in the form', async ({ page }) => {
  await page.goto('/?view=statlab');
  await page.getByTestId('statlab-tab-event_impact').click();
  await page.getByTestId('event-impact-control').selectOption('mobile');
  await expect(page.getByTestId('event-impact-run')).toBeDisabled();
});
