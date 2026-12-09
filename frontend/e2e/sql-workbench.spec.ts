// Interactive SQL Workbench modal (docs/DESIGN.md §6.1, API.md Wave 6 pin 4).
import { inlineSqlParameters } from '../src/components/SqlWorkbench/sqlUtils';
import { expect, kpiStrip, test } from './test';

test('opens from HeaderBar, builds working set, runs with Ctrl+Enter, sorts, and restores focus on Escape', async ({
  page,
}) => {
  await page.goto('/');
  await expect(kpiStrip(page).locator('[data-kpi-id]')).toHaveCount(5);

  const trigger = page.getByTestId('open-sql-workbench');
  await trigger.click();

  const modal = page.getByTestId('sql-workbench-modal');
  await expect(modal).toBeVisible();
  await expect(page.getByTestId('sql-active-dataset')).toContainText('NovaCart');

  // Schema panel loads governed vw_* views first.
  const schemaPanel = page.getByTestId('sql-schema-panel');
  await expect(schemaPanel.getByTestId('schema-object-vw_channel_funnel')).toBeVisible();
  await expect(schemaPanel.getByTestId('schema-object-fact_sessions')).toBeVisible();

  // Check two columns into the working set and verify chips appear.
  await schemaPanel.getByTestId('schema-col-check-vw_channel_funnel-channel').check();
  await schemaPanel.getByTestId('schema-col-check-vw_channel_funnel-revenue').check();
  await expect(page.getByTestId('working-set-chip-channel')).toBeVisible();
  await expect(page.getByTestId('working-set-chip-revenue')).toBeVisible();

  // Insert SELECT writes a SELECT skeleton from the working set.
  await page.getByTestId('sql-insert-select').click();
  const editorContent = page.getByTestId('sql-codemirror-editor').locator('.cm-content');
  await expect(editorContent).toContainText('SELECT');
  await expect(editorContent).toContainText('channel');
  await expect(editorContent).toContainText('revenue');
  await expect(editorContent).toContainText('FROM vw_channel_funnel');

  // Press Ctrl+Enter inside CodeMirror to run the query.
  const queryResponse = page.waitForResponse(
    (res) => res.url().endsWith('/api/sql/query') && res.request().method() === 'POST',
  );
  await editorContent.click();
  await page.keyboard.press('Control+Enter');
  expect((await queryResponse).status()).toBe(200);

  const table = page.getByTestId('sql-results-table');
  await expect(table).toBeVisible();
  await expect(page.getByTestId('sql-results-status')).toContainText(/\d+ rows?/);

  // Click a column header to sort displayed rows ascending, then descending.
  const firstHeader = table.locator('thead th button').first();
  await firstHeader.click();
  await expect(table.locator('thead th').nth(1)).toHaveAttribute('aria-sort', 'ascending');
  await firstHeader.click();
  await expect(table.locator('thead th').nth(1)).toHaveAttribute('aria-sort', 'descending');

  // Press Escape to close the modal and restore focus to the HeaderBar SQL button.
  await page.keyboard.press('Escape');
  await expect(modal).toBeHidden();
  await expect(trigger).toBeFocused();
});

test('opens from SQL Inspector trace with bound params, runs, and inlines parameters', async ({
  page,
}) => {
  await page.goto('/');
  await kpiStrip(page).getByRole('button', { name: 'View SQL' }).click();

  const inspector = page.getByRole('dialog', { name: 'SQL Inspector · KPI Summary' });
  await expect(inspector).toBeVisible();

  await inspector.getByTestId('open-trace-in-workbench').first().click();

  // Drawer closes and Workbench opens pre-loaded with the trace SQL.
  await expect(inspector).toBeHidden();
  const modal = page.getByTestId('sql-workbench-modal');
  await expect(modal).toBeVisible();
  await expect(page.getByTestId('sql-trace-origin')).toContainText('Loaded from SQL Inspector');

  const editorContent = page.getByTestId('sql-codemirror-editor').locator('.cm-content');
  await expect(editorContent).toContainText(/FROM\s+vw_\w+/);

  // Run the pre-loaded query (sending bound params if present).
  const queryResponse = page.waitForResponse(
    (res) => res.url().endsWith('/api/sql/query') && res.request().method() === 'POST',
  );
  await page.getByTestId('sql-run-button').click();
  expect((await queryResponse).status()).toBe(200);
  await expect(page.getByTestId('sql-results-table')).toBeVisible();

  // If the KPI trace included `?` parameters, test the secondary "Inline parameters" action.
  const inlineButton = page.getByTestId('sql-inline-params');
  if ((await inlineButton.count()) > 0) {
    await expect(page.getByTestId('sql-params-bar')).toBeVisible();
    await inlineButton.click();
    await expect(page.getByTestId('sql-params-bar')).toHaveCount(0);
  }
});

test('renders read-only guard errors (sql_forbidden) and syntax errors with line/column', async ({
  page,
}) => {
  await page.goto('/');
  await page.getByTestId('open-sql-workbench').click();
  await expect(page.getByTestId('sql-workbench-modal')).toBeVisible();

  const editorContent = page.getByTestId('sql-codemirror-editor').locator('.cm-content');

  // 1. Forbidden DDL statement triggers sql_forbidden.
  await editorContent.click();
  await page.keyboard.press('Control+A');
  await page.keyboard.type('DROP TABLE fact_sessions');

  const forbiddenRes = page.waitForResponse((res) => res.url().endsWith('/api/sql/query'));
  await page.getByTestId('sql-run-button').click();
  expect((await forbiddenRes).status()).toBe(400);

  const errorBanner = page.getByTestId('sql-error-banner');
  await expect(errorBanner).toBeVisible();
  await expect(errorBanner).toHaveAttribute('data-error-code', 'sql_forbidden');
  await expect(errorBanner).toContainText('Blocked by read-only SQL guard');

  // 2. Syntax error triggers sql_syntax_error with line/column badge and editor highlight.
  await editorContent.click();
  await page.keyboard.press('Control+A');
  await page.keyboard.type('SELEC * FROM vw_channel_funnel');

  const syntaxRes = page.waitForResponse((res) => res.url().endsWith('/api/sql/query'));
  await page.getByTestId('sql-run-button').click();
  expect((await syntaxRes).status()).toBe(400);

  await expect(errorBanner).toHaveAttribute('data-error-code', 'sql_syntax_error');
  await expect(page.getByTestId('sql-error-location')).toContainText(/Line \d+, Col \d+/);
  await expect(page.locator('.cm-sl-error-line')).toHaveCount(1);
});

test('downloads CSV from /api/sql/export with dataset timestamp filename', async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('open-sql-workbench').click();
  await expect(page.getByTestId('sql-workbench-modal')).toBeVisible();

  // Wait for schema and default query to populate.
  await expect(page.getByTestId('sql-run-button')).toBeEnabled();

  const exportRes = page.waitForResponse(
    (res) => res.url().endsWith('/api/sql/export') && res.request().method() === 'POST',
  );
  const downloadPromise = page.waitForEvent('download');
  await page.getByTestId('sql-export-csv').click();

  expect((await exportRes).status()).toBe(200);
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toMatch(/^novacart_\d{8}-\d{4}\.csv$/);
  await expect(page.getByTestId('sql-export-status')).toContainText('Downloaded');
});

test('surfaces busy 408 timeout, 32 MB size-cap truncation, and failed CSV export clearly', async ({
  page,
}) => {
  await page.goto('/');
  await page.getByTestId('open-sql-workbench').click();
  await expect(page.getByTestId('sql-workbench-modal')).toBeVisible();
  await expect(page.getByTestId('sql-run-button')).toBeEnabled();

  // 1. Busy 408 sql_timeout within 0.5s -> "busy — try again"
  await page.route('**/api/sql/query', async (route) => {
    await route.fulfill({
      status: 408,
      contentType: 'application/json',
      body: JSON.stringify({
        error: {
          code: 'sql_timeout',
          message: 'Too many SQL Workbench queries are running; try again in a few seconds.',
        },
      }),
    });
  });
  await page.getByTestId('sql-run-button').click();
  const errorBanner = page.getByTestId('sql-error-banner');
  await expect(errorBanner).toHaveAttribute('data-error-code', 'sql_timeout');
  await expect(errorBanner).toContainText('busy — try again');
  await page.unroute('**/api/sql/query');

  // 2. Truncated with fewer rows than limit (32 MB display cap)
  await page.route('**/api/sql/query', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        dataset: 'novacart',
        columns: [{ name: 'channel', dtype: 'VARCHAR', role: 'categorical' }],
        rows: [['Email'], ['Direct']],
        row_count: 2,
        truncated: true,
        limit: 1000,
        elapsed_ms: 12.4,
        sql: [{ label: 'SQL Workbench query', sql: 'SELECT channel FROM vw_channel_funnel', params: [] }],
      }),
    });
  });
  await page.getByTestId('sql-run-button').click();
  await expect(page.getByTestId('sql-truncated-badge')).toContainText('32 MB cap');
  await page.unroute('**/api/sql/query');

  // 3. Cut-off / aborted CSV export shows an error banner
  await page.route('**/api/sql/export', async (route) => {
    await route.abort('connectionreset');
  });
  await page.getByTestId('sql-export-csv').click();
  await expect(errorBanner).toBeVisible();
  await page.unroute('**/api/sql/export');

  // 4. Tiny non-zero numeric values render with significant digits (never rounded to "0")
  await page.route('**/api/sql/query', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        dataset: 'novacart',
        columns: [{ name: 'p_value', dtype: 'DOUBLE', role: 'numeric' }],
        rows: [[6.56e-9], [0]],
        row_count: 2,
        truncated: false,
        limit: 1000,
        elapsed_ms: 2.1,
        sql: [{ label: 'SQL Workbench query', sql: 'SELECT 6.56e-9 AS p_value', params: [] }],
      }),
    });
  });
  await page.getByTestId('sql-run-button').click();
  const rows = page.getByTestId('sql-result-row');
  await expect(rows.nth(0)).toContainText('6.56e-9');
  await expect(rows.nth(1)).toContainText('0');
  await page.unroute('**/api/sql/query');
});

test('inlineSqlParameters safely handles negative numbers, quotes, backslashes, and ?/-- inside strings', () => {
  expect(inlineSqlParameters('SELECT 10 -? AS x', [-5])).toBe('SELECT 10 - (-5) AS x');
  expect(inlineSqlParameters('SELECT ? AS name', ["O'Brien"])).toBe("SELECT 'O''Brien' AS name");
  expect(inlineSqlParameters('SELECT ? AS path', ['C:\\tmp\\data'])).toBe(
    "SELECT 'C:\\tmp\\data' AS path",
  );
  expect(
    inlineSqlParameters("SELECT '?' AS q, '--not a comment' AS c, ? AS v", [-5]),
  ).toBe("SELECT '?' AS q, '--not a comment' AS c, (-5) AS v");
});

test('Escape leaves editor first without losing query, warns on extra params, and allows cancelling export', async ({
  page,
}) => {
  await page.goto('/');
  await kpiStrip(page).getByRole('button', { name: 'View SQL' }).click();
  await page.getByTestId('open-trace-in-workbench').first().click();

  const modal = page.getByTestId('sql-workbench-modal');
  await expect(modal).toBeVisible();

  // Editor content exposes accessible aria-label.
  const editorContent = page.getByTestId('sql-codemirror-editor').locator('.cm-content');
  await expect(editorContent).toHaveAttribute('aria-label', 'SQL query editor');

  // Remove `?` placeholders from SQL -> extra bound values trigger mismatch warning + "Clear values".
  await editorContent.click();
  await page.keyboard.press('Control+A');
  await page.keyboard.type('SELECT channel FROM vw_channel_funnel');
  if ((await page.getByTestId('sql-params-bar').count()) > 0) {
    await expect(page.getByTestId('sql-param-mismatch')).toContainText('no ? placeholders');
    await page.getByTestId('sql-clear-params').click();
    await expect(page.getByTestId('sql-params-bar')).toHaveCount(0);
  }

  // First Escape while focused in the editor blurs the editor without closing the modal.
  await editorContent.click();
  await page.keyboard.press('Escape');
  await expect(modal).toBeVisible();
  await expect(editorContent).toContainText('SELECT channel FROM vw_channel_funnel');
  await expect(page.getByTestId('sql-workbench-close')).toBeFocused();

  // Hanging CSV export can be cancelled cleanly without leaving UI stuck.
  let releaseExport!: () => void;
  const exportBlocked = new Promise<void>((resolve) => {
    releaseExport = resolve;
  });
  await page.route('**/api/sql/export', async (route) => {
    await exportBlocked;
    await route.abort();
  });
  await page.getByTestId('sql-export-csv').click();
  await expect(page.getByTestId('sql-export-cancel')).toBeVisible();
  await page.getByTestId('sql-export-cancel').click();
  releaseExport();
  await expect(page.getByTestId('sql-export-csv')).toBeVisible();
  await expect(page.getByTestId('sql-export-status')).toContainText('cancelled');
  await page.unroute('**/api/sql/export');

  // Second Escape (outside editor) closes modal and restores focus cleanly.
  await page.getByTestId('sql-workbench-close').focus();
  await page.keyboard.press('Escape');
  await expect(modal).toBeHidden();
});

test('SQL typed while the schema is still loading is not replaced by the starter query', async ({
  page,
}) => {
  let release = () => {};
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route('**/api/sql/schema/**', async (route) => {
    await held;
    await route.continue();
  });
  await page.goto('/');
  await page.getByTestId('open-sql-workbench').click();
  const editorContent = page.getByTestId('sql-codemirror-editor').locator('.cm-content');
  await editorContent.click();
  await page.keyboard.type('SELECT 42 AS answer');
  release();
  await expect(
    page.getByTestId('sql-schema-panel').getByTestId('schema-object-vw_channel_funnel'),
  ).toBeVisible();
  await expect(editorContent).toHaveText('SELECT 42 AS answer');
});
