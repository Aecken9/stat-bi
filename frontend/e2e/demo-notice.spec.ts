// The public demo tells the UI about itself in the headers of /api/health (docs/deploy.md).
import { expect, test } from '@playwright/test';

test('the upload dialog states the usual 50 MB cap and no demo notice', async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('upload-csv-button').click();
  const dialog = page.getByTestId('csv-upload-modal');
  await expect(dialog).toContainText('max 50 MB');
  await expect(dialog.getByTestId('demo-upload-notice')).toHaveCount(0);
});

test('on the demo the dialog states the server cap and that uploads are shared', async ({
  page,
}) => {
  await page.route('**/api/health', async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      headers: {
        ...response.headers(),
        'x-statlens-demo': '1',
        'x-statlens-max-upload-bytes': String(2 * 1024 * 1024),
      },
    });
  });
  const health = page.waitForResponse('**/api/health');
  await page.goto('/');
  await health;
  await page.getByTestId('upload-csv-button').click();
  const dialog = page.getByTestId('csv-upload-modal');
  await expect(dialog).toContainText('max 2 MB');
  await expect(dialog).not.toContainText('50 MB');
  await expect(dialog.getByTestId('demo-upload-notice')).toContainText(
    'every visitor can see and query',
  );
  // Refused in the browser, before any byte is sent.
  await dialog.getByTestId('csv-file-input').setInputFiles({
    name: 'big.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from(`value\n${'1\n'.repeat(1_100_000)}`),
  });
  await expect(dialog).toContainText('exceeds the 2 MB limit');
});
