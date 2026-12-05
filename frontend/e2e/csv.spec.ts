// Bring your own CSV. The fixture and its planted checks: e2e/fixtures/make_leads_csv.py.
import { fileURLToPath } from 'node:url';
import type { Page } from '@playwright/test';
import { expect, expectModuleResult, openModule, test } from './test';

const LEADS_CSV = fileURLToPath(new URL('./fixtures/leads.csv', import.meta.url));
const PROFILED_COLUMNS = [
  'signup_date',
  'channel',
  'plan',
  'deal_value',
  'response_hours',
  'converted',
];

async function openUploadModal(page: Page) {
  await page.goto('/');
  await page.getByTestId('upload-csv-button').click();
  await expect(page.getByTestId('csv-upload-modal')).toBeVisible();
}

async function uploadLeads(page: Page) {
  await openUploadModal(page);
  await page.getByTestId('csv-file-input').setInputFiles(LEADS_CSV);
  await expect(page.getByTestId('csv-upload-modal')).toBeHidden();
  await expect(page.getByTestId('overview-card-deal_value')).toBeVisible();
}

test('an upload gets an overview card per column in Traditional BI', async ({ page }) => {
  await uploadLeads(page);

  await expect(page.getByTestId('dataset-select')).toHaveValue(/^upload_[0-9a-f]{6}$/);
  const overview = page.getByTestId('dataset-overview');
  await expect(overview).toContainText('leads.csv');
  await expect(overview).toContainText(/Rows:\s*600/);
  await expect(overview.locator('[data-testid^="overview-card-"]')).toHaveCount(
    PROFILED_COLUMNS.length,
  );
  for (const column of PROFILED_COLUMNS) {
    await expect(page.getByTestId(`overview-card-${column}`)).toBeVisible();
  }
  await expect(page.getByTestId('overview-card-channel')).toContainText('Categorical');
  await expect(page.getByTestId('overview-card-deal_value')).toContainText('443.35');
  await expect(page.getByTestId('overview-check-count')).toHaveCount(0);
});

test('the Statistical Lens flags skew, a small group and missing values', async ({ page }) => {
  await uploadLeads(page);
  await page.getByTestId('lens-toggle-statistical').click();

  await expect(page.getByTestId('overview-check-count')).toContainText('5 Lens checks');
  await expect(page.getByTestId('overview-check-skew-deal_value')).toContainText('skew 5.34');
  await expect(page.getByTestId('overview-check-small_n-channel')).toContainText(
    'Trade Show has only 12 rows',
  );
  await expect(page.getByTestId('overview-check-missing-response_hours')).toContainText(
    '36 of 600 rows (6.0%)',
  );
});

test('Investigate runs the skew check in the Stat Lab on the upload', async ({ page }) => {
  await uploadLeads(page);
  await page.getByTestId('lens-toggle-statistical').click();
  await page.getByTestId('overview-investigate-skew-deal_value').click();

  await expect(page.getByTestId('statlab-preset-banner')).toContainText('Metric: deal_value');
  await expect(page.getByTestId('statlab-tab-distribution')).toHaveAttribute(
    'aria-selected',
    'true',
  );
  const panel = await expectModuleResult(page);
  await expect(panel.getByRole('row', { name: /Arithmetic Mean/ })).toContainText('827.91');
  await expect(panel).toContainText('443.35');
});

test('all four Stat Lab modules give a result on the upload', async ({ page }) => {
  await uploadLeads(page);
  await page.getByRole('button', { name: /^Stat Lab/ }).click();
  await expect(page.getByTestId('statlab-workbench')).toContainText('leads');

  await test.step('hypothesis: conversion by plan', async () => {
    await page.getByTestId('hypothesis-metric').selectOption('converted');
    await page.getByTestId('hypothesis-group-by').selectOption('plan');
    await page.getByTestId('hypothesis-mode-two').click();
    await page.getByTestId('hypothesis-group-a').selectOption('Basic');
    await page.getByTestId('hypothesis-group-b').selectOption('Pro');
    await page.getByTestId('hypothesis-run').click();
    const panel = await expectModuleResult(page);
    await expect(panel).toContainText('Rate of converted = 1');
    await expect(panel.getByRole('row', { name: /^Basic/ })).toContainText('365');
    await expect(panel.getByRole('row', { name: /^Pro/ })).toContainText('235');
  });

  await test.step('regression: deal value on plan', async () => {
    await page.getByTestId('statlab-tab-regression').click();
    await page.getByTestId('regression-outcome').selectOption('deal_value');
    const plan = page.getByTestId('regression-predictor-plan');
    if ((await plan.getAttribute('aria-pressed')) !== 'true') await plan.click();
    await page.getByTestId('regression-run').click();
    const panel = await expectModuleResult(page);
    await expect(panel.getByTestId('regression-forest-plot')).toBeVisible();
    await expect(panel).toContainText(/Observations \(n\)\s*600/);
    await expect(panel.getByRole('row', { name: /^plan/ }).first()).toBeVisible();
  });

  await test.step('time series: rows per day', async () => {
    await page.getByTestId('statlab-tab-timeseries').click();
    await page.getByTestId('timeseries-metric').selectOption('rows');
    await page.getByTestId('timeseries-run').click();
    const panel = await expectModuleResult(page);
    await expect(panel).toContainText('180 periods observed · 30 forecast');
  });

  await test.step('distribution: deal value', async () => {
    await page.getByTestId('statlab-tab-distribution').click();
    await page.getByTestId('distribution-metric').selectOption('deal_value');
    await page.getByTestId('distribution-run').click();
    await expectModuleResult(page);
    await expect(openModule(page).getByRole('row', { name: /Arithmetic Mean/ })).toContainText(
      '827.91',
    );
  });
});

test('a file that is not a CSV is refused and the modal stays usable', async ({ page }) => {
  await openUploadModal(page);
  const input = page.getByTestId('csv-file-input');
  const error = page.getByTestId('csv-upload-error');

  await test.step('wrong extension', async () => {
    await input.setInputFiles({
      name: 'notes.txt',
      mimeType: 'text/plain',
      buffer: Buffer.from('not a table\n'),
    });
    await expect(error).toHaveAttribute('data-error-code', 'upload_invalid');
    await expect(error).toContainText('Only .csv files are accepted');
  });

  await test.step('binary content behind a .csv name, refused by the API', async () => {
    const refused = page.waitForResponse((response) =>
      response.url().endsWith('/api/datasets/upload'),
    );
    await input.setInputFiles({
      name: 'photo.csv',
      mimeType: 'text/csv',
      buffer: Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x00, 0x00]),
    });
    expect((await refused).status()).toBe(400);
    await expect(error).toHaveAttribute('data-error-code', 'upload_invalid');
    await expect(error).toContainText(/binary|UTF-8/);
  });

  await test.step('a good file still uploads from the same modal', async () => {
    await expect(page.getByTestId('csv-upload-modal')).toBeVisible();
    await input.setInputFiles(LEADS_CSV);
    await expect(page.getByTestId('csv-upload-modal')).toBeHidden();
    await expect(page.getByTestId('overview-card-deal_value')).toBeVisible();
  });
});
