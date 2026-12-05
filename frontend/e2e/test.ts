import { expect, test as base, type Locator, type Page } from '@playwright/test';

/** `test` that also fails on an uncaught page error or a 5xx from the app. */
export const test = base.extend<{ appHealth: void }>({
  appHealth: [
    async ({ page }, provide) => {
      const problems: string[] = [];
      page.on('pageerror', (error) => problems.push(`page error: ${error.message}`));
      page.on('response', (response) => {
        if (response.status() >= 500) problems.push(`${response.status()} ${response.url()}`);
      });
      await provide();
      expect(problems).toEqual([]);
    },
    { auto: true },
  ],
});

export { expect };

export const kpiStrip = (page: Page): Locator =>
  page.getByRole('region', { name: 'KPI summary strip' });

export const kpiCard = (page: Page, id: string): Locator =>
  kpiStrip(page).locator(`[data-kpi-id="${id}"]`);

export const chartCard = (page: Page, id: 'trend' | 'channel' | 'campaigns' | 'aov'): Locator =>
  page.locator(`[data-chart-card="${id}"]`);

/** The Stat Lab keeps all four modules mounted; only the open tab's panel is visible. */
export const openModule = (page: Page): Locator =>
  page.getByTestId('statlab-workbench').getByRole('tabpanel').filter({ visible: true }).first();

/** Assert that the open module shows a finished result and no error. */
export async function expectModuleResult(page: Page): Promise<Locator> {
  const panel = openModule(page);
  await expect(panel.getByTestId('interpretation-card')).toBeVisible();
  await expect(panel.getByText('Updating…')).toHaveCount(0);
  await expect(panel.getByTestId('statlab-error-banner')).toHaveCount(0);
  return panel;
}
