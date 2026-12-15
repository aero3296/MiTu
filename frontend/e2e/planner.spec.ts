import { expect, test } from '@playwright/test';

const toCents = (raw: string): number => {
  const m = raw.trim().match(/^¥\s*([\d,]+)\.(\d{2})$/);
  expect(m, `Invalid currency: ${raw}`).not.toBeNull();
  return Number(m![1].replace(/,/g, '')) * 100 + Number(m![2]);
};

test('Chinese planner budget, 390px layout, save and history', async ({ page }) => {
  let deleteUrl = '';
  try {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto('/');
    await expect(page).toHaveTitle(/觅途/);
    await expect(page.locator('.nav-bar__title')).toHaveText('觅途');
    await page.getByRole('button', { name: '开始规划', exact: true }).click();
    const saveBtn = page.getByRole('button', { name: '保存行程', exact: true });
    await expect(saveBtn).toBeVisible({ timeout: 30_000 });

    const values = page.locator('.ios-budget-item__value');
    await expect(values).toHaveCount(5);
    const sum = (await values.allTextContents()).reduce((a, t) => a + toCents(t), 0);
    expect(sum).toBe(toCents(await page.locator('.ios-budget-total strong').innerText()));
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);

    const saveWait = page.waitForResponse((r) => r.request().method() === 'POST' && new URL(r.url()).pathname.endsWith('/trip/save'));
    await saveBtn.click();
    const saveRes = await saveWait;
    expect(saveRes.status()).toBe(200);
    const saveBody = await saveRes.json();
    const savedId = String(saveBody.trip_id ?? saveBody.id ?? saveBody.data?.trip_id ?? '');
    expect(savedId).toMatch(/^trip_[a-f0-9]{32}$/);
    deleteUrl = saveRes.url().replace(/\/save(\?.*)?$/, `/${encodeURIComponent(savedId)}`);

    const listWait = page.waitForResponse((r) => r.request().method() === 'GET' && /\/trip\/?$/.test(new URL(r.url()).pathname));
    await page.getByText('历史列表', { exact: true }).first().click();
    const listRes = await listWait;
    expect(listRes.status()).toBe(200);
    const body = await listRes.json();
    const items = Array.isArray(body) ? body : body.items ?? body.data?.items ?? [];
    expect(items.some((x: { trip_id?: unknown; id?: unknown }) => String(x.trip_id ?? x.id) === savedId)).toBe(true);
  } finally {
    if (deleteUrl) expect((await page.request.delete(deleteUrl)).ok()).toBe(true);
  }
});


test('离线调整和草稿导出不会静默保存', async ({ page }) => {
  await page.goto('/');
  const button = (name: string) => page.getByRole('button', { name, exact: true });
  await button('开始规划').click();
  const tripIdEl = page.getByTestId('trip-id-value');
  await expect(tripIdEl).toBeVisible({ timeout: 30_000 });
  const trip_id = (await tripIdEl.innerText()).trim();
  expect(trip_id).toMatch(/^trip_[a-f0-9]{32}$/);
  await page.locator('.ios-textarea:visible').fill('请安排火星旅行');
  await button('智能调整').click();
  await expect(page.getByText(/未找到可执行的调整/)).toBeVisible();
  await page.locator('.ios-textarea:visible').fill('取消景点');
  await button('智能调整').click();
  await expect(page.getByText('行程已智能调整。')).toBeVisible();
  for (const format of ['Markdown', 'PDF']) {
    const wait = page.waitForEvent('download');
    await button('导出 ' + format).click();
    const file = await wait;
    expect(file.suggestedFilename()).toMatch(/^觅途-/);
    expect(await file.failure()).toBeNull();
    await file.delete();
  }
  expect((await page.request.get('/api/trip/' + trip_id)).status()).toBe(404);
});
