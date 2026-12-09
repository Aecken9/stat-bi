// Keyboard, screen-reader and error-message behaviour added by the W7 accessibility sweep.
import { fileURLToPath } from 'node:url';
import type { Page } from '@playwright/test';
import { expect, kpiStrip, test } from './test';

const LEADS_CSV = fileURLToPath(new URL('./fixtures/leads.csv', import.meta.url));

async function openWorkbench(page: Page) {
  await page.goto('/');
  await expect(kpiStrip(page).locator('[data-kpi-id]')).toHaveCount(5);
  await page.getByTestId('open-sql-workbench').click();
  await expect(page.getByTestId('sql-workbench-modal')).toBeVisible();
  await expect(page.getByTestId('sql-schema-panel').getByTestId('schema-object-vw_channel_funnel')).toBeVisible();
}

async function runQuery(page: Page, sql: string) {
  const editor = page.getByTestId('sql-codemirror-editor').locator('.cm-content');
  await editor.click();
  await page.keyboard.press('Control+A');
  await page.keyboard.type(sql);
  await page.getByTestId('sql-run-button').click();
}

test('the skip link is the first tab stop and moves focus to the main content', async ({
  page,
}) => {
  await page.goto('/');
  await expect(kpiStrip(page).locator('[data-kpi-id]')).toHaveCount(5);
  await page.keyboard.press('Tab');
  const skip = page.getByRole('link', { name: 'Skip to main content' });
  await expect(skip).toBeFocused();
  await expect(skip).toBeVisible();
  await page.keyboard.press('Enter');
  await expect(page.locator('main#main-content')).toBeFocused();
});

test('landmarks: one banner, navigation, main and a single h1', async ({ page }) => {
  await page.goto('/');
  await expect(kpiStrip(page).locator('[data-kpi-id]')).toHaveCount(5);
  await expect(page.getByRole('banner')).toHaveCount(1);
  await expect(page.getByRole('main')).toHaveCount(1);
  await expect(page.getByRole('navigation', { name: 'Views' })).toHaveCount(1);
  await expect(page.getByRole('heading', { level: 1 })).toHaveCount(1);
});

test('async results are announced through the shared live region', async ({ page }) => {
  await page.goto('/?view=explore');
  await expect(page.getByTestId('live-announcer')).toContainText('Scan finished: 33 tests');
});

test('charts have a text alternative and a data table', async ({ page }) => {
  await page.goto('/?lens=statistical');
  const card = page.locator('[data-chart-card="campaigns"]');
  await expect(card.getByRole('img').first()).toHaveAttribute(
    'aria-label',
    /Conversion.*Campaign Sessions|Chart/,
  );
  const toggle = card.getByRole('button', { name: /data table$/ });
  await toggle.click();
  await expect(toggle).toHaveAttribute('aria-expanded', 'true');
  await expect(card.getByRole('region', { name: 'Chart data table' })).toBeVisible();
  await expect(card.getByRole('table').locator('tbody tr').first()).toBeVisible();
  await card.getByRole('button', { name: 'Hide data table' }).click();
  await expect(card.getByRole('table')).toHaveCount(0);
});

test('with reduced motion requested, nothing animates or transitions', async ({ browser }) => {
  const context = await browser.newContext({ reducedMotion: 'reduce' });
  const page = await context.newPage();
  await page.goto('/');
  await expect(kpiStrip(page).locator('[data-kpi-id]')).toHaveCount(5);
  const durations = await page.evaluate(() => {
    const probe = document.createElement('div');
    probe.className = 'animate-pulse transition-colors';
    document.body.appendChild(probe);
    const style = getComputedStyle(probe);
    const out = { animation: style.animationDuration, transition: style.transitionDuration };
    probe.remove();
    return out;
  });
  expect(Number.parseFloat(durations.animation)).toBeLessThan(0.001);
  expect(Number.parseFloat(durations.transition)).toBeLessThan(0.001);
  await context.close();
});

test('the Data switcher listbox opens on the current source and follows the arrow keys', async ({
  page,
}) => {
  await page.goto('/');
  await page.getByTestId('upload-csv-button').click();
  await page.getByTestId('csv-file-input').setInputFiles(LEADS_CSV);
  await expect(page.getByTestId('csv-upload-modal')).toBeHidden();
  await expect(page.getByTestId('overview-card-deal_value')).toBeVisible();

  await page.getByTestId('open-sql-workbench').click();
  await expect(page.getByTestId('sql-workbench-modal')).toBeVisible();
  const trigger = page.getByTestId('sql-data-switcher');
  await trigger.focus();
  await page.keyboard.press('ArrowDown');

  const listbox = page.getByRole('listbox', { name: 'Choose dataset source' });
  await expect(listbox).toBeVisible();
  const options = listbox.getByRole('option');
  await expect(options).toHaveCount(2);
  // The upload is the active source, so it holds focus first.
  await expect(options.nth(1)).toBeFocused();
  await page.keyboard.press('ArrowUp');
  await expect(options.nth(0)).toBeFocused();
  await page.keyboard.press('ArrowUp');
  await expect(options.nth(1)).toBeFocused();
  await page.keyboard.press('Home');
  await expect(options.nth(0)).toBeFocused();
  await page.keyboard.press('End');
  await expect(options.nth(1)).toBeFocused();

  await page.keyboard.press('Escape');
  await expect(listbox).toBeHidden();
  await expect(trigger).toBeFocused();
  // The workbench itself stays open after the first Escape.
  await expect(page.getByTestId('sql-workbench-modal')).toBeVisible();
});

test('result columns resize with the keyboard', async ({ page }) => {
  await openWorkbench(page);
  await runQuery(page, 'SELECT channel, month, sessions FROM vw_channel_funnel LIMIT 20');
  await expect(page.getByTestId('sql-results-table')).toBeVisible();

  const handle = page.getByTestId('sql-col-resize-channel');
  await handle.focus();
  await expect(handle).toHaveAttribute('role', 'separator');
  const before = Number(await handle.getAttribute('aria-valuenow'));
  await page.keyboard.press('ArrowRight');
  await expect(handle).toHaveAttribute('aria-valuenow', String(before + 16));
  await page.keyboard.press('Shift+ArrowLeft');
  await expect(handle).toHaveAttribute('aria-valuenow', String(before + 16 - 64 < 72 ? 72 : before + 16 - 64));
  await page.keyboard.press('End');
  await expect(handle).toHaveAttribute('aria-valuenow', '640');
  await page.keyboard.press('Enter');
  await expect(handle).toHaveAttribute('aria-valuenow', String(before));
});

test('sql_resource_limit shows a plain message with advice, not a raw code', async ({ page }) => {
  await page.route('**/api/sql/query', (route) =>
    route.fulfill({
      status: 400,
      contentType: 'application/json',
      body: JSON.stringify({
        error: { code: 'sql_resource_limit', message: 'Query exceeded the resource limit.' },
      }),
    }),
  );
  await openWorkbench(page);
  await runQuery(page, 'SELECT * FROM vw_sessions');
  const banner = page.getByTestId('sql-error-banner');
  await expect(banner).toHaveAttribute('data-error-code', 'sql_resource_limit');
  await expect(banner).toContainText('Query stopped: it needed too many resources');
  await expect(banner).toContainText('Narrow it with a filter');
  await expect(banner).toHaveAttribute('role', 'alert');
});

test('a streamed export without count headers still reports its row count', async ({ page }) => {
  await page.route('**/api/sql/export', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'text/csv',
      headers: { 'Content-Disposition': 'attachment; filename="rows.csv"' },
      body: 'a,b\n1,"x\ny"\n2,z\n3,w\n',
    }),
  );
  await openWorkbench(page);
  await runQuery(page, 'SELECT channel, month FROM vw_channel_funnel LIMIT 5');
  await expect(page.getByTestId('sql-results-table')).toBeVisible();
  await page.getByTestId('sql-export-csv').click();
  await expect(page.getByTestId('sql-export-status')).toContainText('Downloaded rows.csv (3 rows)');
});

test('a streamed export that reached the cap says rows are missing', async ({ page }) => {
  const rows = ['n'];
  for (let i = 1; i <= 1_000_000; i += 1) rows.push(String(i));
  await page.route('**/api/sql/export', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'text/csv',
      headers: { 'Content-Disposition': 'attachment; filename="big.csv"' },
      body: `${rows.join('\n')}\n`,
    }),
  );
  await openWorkbench(page);
  await runQuery(page, 'SELECT channel FROM vw_channel_funnel LIMIT 5');
  await expect(page.getByTestId('sql-results-table')).toBeVisible();
  await page.getByTestId('sql-export-csv').click();
  await expect(page.getByTestId('sql-export-status')).toContainText('1,000,000 rows');
  await expect(page.getByTestId('sql-export-status')).toContainText('may have been capped');
});

test('a Stat Lab error shows the API message and module-specific advice in one format', async ({
  page,
}) => {
  await page.route('**/api/statlab/event-impact', (route) =>
    route.fulfill({
      status: 422,
      contentType: 'application/json',
      body: JSON.stringify({
        error: { code: 'insufficient_data', message: 'not enough weeks before the event' },
      }),
    }),
  );
  await page.goto('/?view=statlab');
  await page.getByTestId('statlab-tab-event_impact').click();
  await page.getByTestId('event-impact-run').click();
  const banner = page.getByTestId('statlab-error-banner');
  await expect(banner).toHaveAttribute('data-error-code', 'insufficient_data');
  await expect(banner).toContainText('Not enough weeks before the event.');
  await expect(banner).toContainText('Move the event date or use fewer weeks before and after:');
  await expect(banner).not.toContainText('widen the date range');
});

test('Event Impact statistics read in plain language with their units', async ({ page }) => {
  await page.goto('/?view=statlab');
  await page.getByTestId('statlab-tab-event_impact').click();
  await page.getByTestId('event-impact-run').click();
  const card = page.getByTestId('interpretation-card');
  await expect(card).toBeVisible();
  await card.getByRole('tab', { name: /Statistical Details/ }).click();
  await expect(card).toContainText('Estimated effect on the treated group (difference-in-differences) (ms)');
  await expect(card).toContainText('Gap drift per week before the event (ms)');
  await expect(card).toContainText('Week-to-week echo in the gap (lag-1 autocorrelation)');
  await expect(card).not.toContainText('att_ms');
  await expect(card).toContainText(/17\d(\.\d)? ms/);
});

test('Event Impact on a custom numeric column and on counts reads without raw keys', async ({
  page,
}) => {
  // The API names these keys after the metric's unit; "units" is a custom CSV column.
  await page.route('**/api/statlab/event-impact', async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    const stats = body.interpretation.details.statistics;
    body.interpretation.details.statistics = {
      att_units: stats.att_ms,
      se_units: stats.se_ms,
      gap_resid_sd_units: stats.gap_resid_sd_ms,
      pre_trend_slope_count_per_wk: stats.pre_trend_slope_ms_per_wk,
    };
    await route.fulfill({ response, json: body });
  });
  await page.goto('/?view=statlab');
  await page.getByTestId('statlab-tab-event_impact').click();
  await page.getByTestId('event-impact-run').click();
  const card = page.getByTestId('interpretation-card');
  await card.getByRole('tab', { name: /Statistical Details/ }).click();
  await expect(card).toContainText('Estimated effect on the treated group (difference-in-differences)');
  await expect(card).toContainText('Standard error of that effect');
  await expect(card).toContainText('Gap drift per week before the event (daily count)');
  await expect(card).not.toContainText(/att_units|Att units|se_units|Se units/);
});

test('running the same query again is announced again', async ({ page }) => {
  await openWorkbench(page);
  const announcer = page.getByTestId('live-announcer');
  const spoken = () => announcer.evaluate((el) => el.textContent ?? '');
  await runQuery(page, 'SELECT channel FROM vw_channel_funnel LIMIT 5');
  await expect(announcer).toContainText('Query returned 5 rows.');
  const first = await spoken();
  await page.getByTestId('sql-run-button').click();
  // The same sentence, changed only invisibly, so the live region speaks it a second time.
  await expect.poll(spoken).not.toBe(first);
  await expect(announcer).toContainText('Query returned 5 rows.');
});

test('the CSV dialog traps focus, closes on Escape and returns focus to its button', async ({
  page,
}) => {
  await page.goto('/');
  const opener = page.getByTestId('upload-csv-button');
  await opener.focus();
  await page.keyboard.press('Enter');
  const dialog = page.getByTestId('csv-upload-modal');
  await expect(dialog).toBeVisible();
  // Tab never reaches the page behind the dialog (a native modal hands focus to the browser's
  // own controls, which a headless run reports as the body).
  for (let i = 0; i < 8; i += 1) {
    await page.keyboard.press('Tab');
    expect(
      await dialog.evaluate(
        (el) => el.contains(document.activeElement) || document.activeElement === document.body,
      ),
    ).toBe(true);
  }
  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
  await expect(opener).toBeFocused();
});

test('the SQL Inspector traps focus, closes on Escape and returns focus to its button', async ({
  page,
}) => {
  await page.goto('/');
  await expect(kpiStrip(page).locator('[data-kpi-id]')).toHaveCount(5);
  const opener = kpiStrip(page).getByRole('button', { name: 'View SQL' });
  await opener.focus();
  await page.keyboard.press('Enter');
  const dialog = page.getByRole('dialog', { name: /SQL Inspector/ });
  await expect(dialog).toBeVisible();
  for (let i = 0; i < 8; i += 1) {
    await page.keyboard.press('Tab');
    expect(await dialog.evaluate((el) => el.contains(document.activeElement))).toBe(true);
  }
  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
  await expect(opener).toBeFocused();
});
