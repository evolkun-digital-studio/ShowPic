const { chromium } = require('C:/Users/assas/Downloads/EG/node_modules/playwright-core');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { execFileSync } = require('node:child_process');

(async () => {
  const base = 'http://localhost:3001';
  const browser = await chromium.launch({ headless: true,
    executablePath: 'C:/Users/assas/AppData/Local/ms-playwright/chromium-1228/chrome-win64/chrome.exe' });
  const context = await browser.newContext({ viewport: { width: 1440, height: 1100 } });
  const page = await context.newPage();
  const failures = [];
  const checks = [];
  page.on('pageerror', error => { failures.push(error.message); console.log('BROWSER_ERROR', error.message); });
  page.on('response', response => { if (response.status() >= 400 && response.url().includes('/_next/')) console.log('ASSET_ERROR', response.status(), new URL(response.url()).pathname); });
  const check = name => { checks.push(name); console.log('PASS', name); };
  const request = async (path, method = 'GET', data) => {
    const response = await context.request.fetch(base + '/internal/admin/backend' + path, {
      method, data, headers: method === 'GET' ? {} : { Origin: base } });
    assert.ok(response.ok(), `${method} ${path}: ${response.status()} ${await response.text()}`);
    return response.json();
  };
  try {
    await page.goto(base + '/admin/intelligence', { waitUntil: 'domcontentloaded', timeout: 120000 });
    await page.waitForURL('**/admin/login?**');
    check('Anonymous dashboard request requires admin login');
    await page.waitForFunction(() => { const form = document.querySelector('form');
      return form && Object.keys(form).some(key => key.startsWith('__reactProps$') && typeof form[key]?.onSubmit === 'function'); }, { timeout: 45000 });
    await page.getByLabel('Email address').fill('site-admin-ae43bc56@example.com');
    await page.getByLabel('Password', { exact: true }).fill('password123');
    await page.getByRole('button', { name: 'Sign In', exact: true }).click();
    await page.waitForURL('**/admin/intelligence', { timeout: 60000 });
    await page.getByRole('navigation', { name: 'Intelligence sections' }).waitFor({ timeout: 60000 });
    assert.equal(await page.getByText('AI Intelligence is not activated', { exact: false }).count(), 0);
    assert.equal(await page.locator('main').getByRole('alert').count(), 0);
    check('Real admin login, cookie proxy and dashboard load');
    const overview = await request('/intelligence');
    assert.equal(overview.status, 'available');
    assert.equal(typeof overview.metrics.generations, 'number');
    await page.getByRole('button', { name: 'Refresh', exact: true }).click();
    await page.getByRole('navigation', { name: 'Intelligence sections' }).waitFor();
    check('Refresh and real analytics API');
    fs.mkdirSync('docs/evidence/drapecam-ai/activation', { recursive: true });
    await page.screenshot({ path: 'docs/evidence/drapecam-ai/activation/dashboard.png', fullPage: true });
    await page.getByRole('button', { name: 'Settings', exact: true }).click();
    const collection = page.getByLabel('Operational event collection', { exact: true });
    const original = await collection.isChecked();
    await collection.click();
    await page.getByRole('status').filter({ hasText: 'Saved successfully.' }).waitFor();
    await page.reload();
    await page.getByRole('button', { name: 'Settings', exact: true }).click();
    assert.equal(await page.getByLabel('Operational event collection', { exact: true }).isChecked(), !original);
    check('Database-backed event switch persists after refresh');
    execFileSync('docker', ['restart', 'drapecam-verification-api'], { stdio: 'ignore' });
    let alive = false;
    for (let i = 0; i < 40; i++) {
      try { const r = await context.request.get('http://127.0.0.1:8001/healthz'); if (r.ok()) { alive = true; break; } } catch {}
      await page.waitForTimeout(500);
    }
    assert.ok(alive, 'Isolated API restarted');
    const controls = await request('/intelligence/settings');
    assert.equal(controls.flags.event_collection, !original);
    await request('/intelligence/settings', 'PATCH', { expected_revision: controls.revision, flags: { event_collection: original } });
    check('Switch persists after real API restart; original value restored');
    await page.reload();
    await page.getByRole('button', { name: 'Continuous Learning', exact: true }).click();
    const master = page.getByRole('checkbox', { name: 'Master self-learning', exact: true });
    const masterOriginal = await master.isChecked();
    await master.click();
    await page.getByRole('status').filter({ hasText: 'Saved successfully.' }).waitFor();
    await page.reload();
    await page.getByRole('button', { name: 'Continuous Learning', exact: true }).click();
    assert.equal(await page.getByRole('checkbox', { name: 'Master self-learning', exact: true }).isChecked(), !masterOriginal);
    const masterSaved = await request('/settings/self-learning');
    await request('/settings/self-learning', 'PATCH', { expected_revision: masterSaved.revision, enabled: masterOriginal });
    check('Master self-learning switch persists and restores');
    await page.getByRole('button', { name: 'Model Registry', exact: true }).click();
    await page.getByRole('heading', { name: 'DINOv2', exact: true }).waitFor();
    await page.screenshot({ path: 'docs/evidence/drapecam-ai/activation/components.png', fullPage: true });
    check('Optional model health does not block dashboard');
    const jobsControls = await request('/intelligence/settings');
    if (!jobsControls.flags.event_collection) await request('/intelligence/settings', 'PATCH', {
      expected_revision: jobsControls.revision, flags: { event_collection: true } });
    await page.getByRole('button', { name: 'Refresh', exact: true }).click();
    await page.waitForResponse(response => response.url().endsWith('/intelligence/health') && response.ok());
    await page.getByRole('button', { name: 'Jobs & Training', exact: true }).click();
    await page.getByRole('heading', { name: 'Training history', exact: true }).waitFor();
    await page.getByRole('button', { name: 'Process pending events', exact: true }).click();
    await page.getByRole('status').filter({ hasText: 'eligible jobs queued.' }).waitFor();
    check('Background operation invokes actual admin action API');
    assert.equal(await page.locator('main').getByRole('alert').count(), 0);
    assert.deepEqual(failures, []);
    check('No browser runtime errors or section failures');
    const evidence = { date: new Date().toISOString(), environment: 'isolated local Postgres / mock AI',
      url: base + '/admin/intelligence', checks, page_errors: failures, metrics: overview.metrics,
      production_or_paid_provider_tested: false };
    fs.writeFileSync('docs/evidence/drapecam-ai/activation/browser.json', JSON.stringify(evidence, null, 2));
  } finally { await browser.close(); }
})().catch(error => { console.error(error.stack); process.exitCode = 1; });
