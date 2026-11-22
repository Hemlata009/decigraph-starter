import { expect, test, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import path from 'node:path';

const { work } = JSON.parse(readFileSync(path.join(__dirname, '..', '.pages.json'), 'utf8'));
const page_url = (name: string) => 'file://' + path.join(work, name + '.html');
const shots = path.join(__dirname, '..', 'screenshots');

async function open(page: Page, name: string) {
  const problems: string[] = [];
  page.on('console', (message) => { if (message.type() === 'error') problems.push(message.text()); });
  page.on('pageerror', (error) => problems.push(String(error)));
  await page.goto(page_url(name));
  return problems;
}

test('shows every decision with its status in words, not colour alone', async ({ page }) => {
  const problems = await open(page, 'main');
  await expect(page.locator('.node')).toHaveCount(8);
  await expect(page.locator('.edge')).toHaveCount(5);
  await expect(page.getByRole('button', { name: /Use PostgreSQL for orders and payments, Accepted/ })).toBeVisible();
  await expect(page.getByRole('button', { name: /Retry payment provider calls.*not confirmed/ })).toBeVisible();
  await expect(page.locator('#filters button')).toHaveText([/Accepted 5/, /Proposed 1/, /Rejected 1/, /Superseded 1/]);
  await expect(page.locator('#legend')).toContainText('conflicts with');
  await expect(page.locator('#problems')).toHaveText('2 things to check');
  // Nothing is laid out on top of something else.
  const boxes = await page.locator('.node rect').evaluateAll((rects) => rects.map((r) => r.getBoundingClientRect()).map((b) => [b.left, b.top, b.right, b.bottom]));
  for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
    const [a, b] = [boxes[i], boxes[j]];
    expect(a[2] <= b[0] || b[2] <= a[0] || a[3] <= b[1] || b[3] <= a[1], 'nodes ' + i + ' and ' + j + ' overlap').toBe(true);
  }
  await page.screenshot({ path: path.join(shots, 'graph-light.png') });
  expect(problems).toEqual([]);
});

test('selecting a decision shows why, who and what it governs', async ({ page }) => {
  await open(page, 'main');
  await page.getByRole('button', { name: /Use PostgreSQL for orders and payments/ }).click();
  const panel = page.locator('#panel');
  await expect(panel.locator('h2')).toHaveText('Use PostgreSQL for orders and payments');
  await expect(panel).toContainText('Two API servers could not share one SQLite file');
  await expect(panel).toContainText('MongoDB — Payments need multi-row transactions');
  await expect(panel).toContainText('src/shop/payments.py');
  await expect(panel).toContainText('Asha Rao — decider');
  await expect(panel).toContainText('Chen Wei — commenter');
  await expect(panel).toContainText('supersedes: Store orders in SQLite');
  await expect(panel).toContainText('needed by: Payments are idempotent by request key');
  await expect(panel.locator('.timeline li').first()).toContainText('supersede by Asha Rao');
  await page.screenshot({ path: path.join(shots, 'graph-detail.png') });
  await panel.getByRole('button', { name: 'Store orders in SQLite' }).click();
  await expect(panel.locator('h2')).toHaveText('Store orders in SQLite');
  await expect(panel).toContainText('Superseded');
  await page.locator('#svg').click({ position: { x: 5, y: 5 } });
  await expect(panel.locator('h2')).toHaveText('8 decisions');
  await expect(panel).toContainText('due for review on 2026-11-01');
});

test('agent decisions awaiting confirmation are flagged', async ({ page }) => {
  await open(page, 'main');
  await page.locator('.node', { hasText: 'Retry payment provider' }).focus();
  await page.keyboard.press('Enter');
  await expect(page.locator('#panel .flag').first()).toHaveText('Accepted by an AI agent. No person has confirmed it yet.');
  await expect(page.locator('#panel')).toContainText('claude-code (agent) — approver, implementer, linker, proposer');
  await expect(page.locator('#panel')).toContainText('Ben Okoro — sponsor');
  await expect(page.locator('#panel .flag')).toHaveCount(1);
});

test('filtering dims what does not match and the list view agrees', async ({ page }) => {
  await open(page, 'main');
  await page.getByLabel('Filter decisions').fill('payments.py');
  await expect(page.locator('.node:not(.dim)')).toHaveCount(3);
  await page.getByLabel('Filter decisions').fill('chen');
  await expect(page.locator('.node:not(.dim)')).toHaveCount(4);
  await page.getByLabel('Filter decisions').fill('');
  await page.locator('#filters button', { hasText: 'Accepted' }).click();
  await expect(page.locator('.node:not(.dim)')).toHaveCount(3);
  await expect(page.locator('#filters button', { hasText: 'Accepted' })).toHaveAttribute('aria-pressed', 'false');
  await page.getByRole('button', { name: 'List', exact: true }).click();
  await expect(page.locator('#table tbody tr')).toHaveCount(3);
  await expect(page.locator('#table')).toContainText('Offer GraphQL next to REST');
  await page.locator('#table tbody tr', { hasText: 'Keep carts in DynamoDB' }).click();
  await expect(page.locator('#panel')).toContainText('A second database to run is not worth it for carts');
  await page.getByRole('button', { name: 'Graph', exact: true }).click();
  await expect(page.locator('#stage')).toBeVisible();
});

test('a conflict between accepted decisions is visible on the graph', async ({ page }) => {
  await open(page, 'branch');
  await expect(page.locator('.edge.conflicts_with')).toHaveCount(1);
  await expect(page.locator('.edge-label')).toHaveText('⚠ conflict');
  await page.locator('.node', { hasText: 'Carts live in Redis' }).click();
  await expect(page.locator('#panel .flag.error')).toContainText('Conflict: Accepted decisions');
  await expect(page.locator('#panel')).toContainText('conflicts with: Redis is a cache only');
  await page.emulateMedia({ colorScheme: 'dark' });
  await page.screenshot({ path: path.join(shots, 'graph-conflict-dark.png') });
});

test('zoom, fit and dragging keep working', async ({ page }) => {
  await open(page, 'main');
  const transform = () => page.locator('#viewport').getAttribute('transform');
  const before = await transform();
  await page.getByRole('button', { name: 'Zoom in' }).click();
  expect(await transform()).not.toBe(before);
  await page.getByRole('button', { name: 'Fit' }).click();
  expect(await transform()).toBe(before);
  const node = page.locator('.node', { hasText: 'Redis is a cache only' });
  const start = await node.boundingBox();
  await page.mouse.move(start!.x + 20, start!.y + 20);
  await page.mouse.down();
  await page.mouse.move(start!.x + 140, start!.y + 90, { steps: 5 });
  await page.mouse.up();
  const end = await node.boundingBox();
  expect(Math.round(end!.x - start!.x)).toBeGreaterThan(80);
  await expect(page.locator('#panel h2')).toHaveText('8 decisions');     // a drag is not a click
});

test('an empty repository explains what to do', async ({ page }) => {
  const problems = await open(page, 'empty');
  await expect(page.locator('#empty')).toBeVisible();
  await expect(page.locator('#empty')).toContainText('No decisions recorded yet');
  await expect(page.locator('#panel')).toContainText('Nothing recorded yet');
  expect(problems).toEqual([]);
});

test('history view lists every change newest first with one rail per decision', async ({ page }) => {
  const problems = await open(page, 'main');
  await page.getByRole('button', { name: 'History', exact: true }).click();
  await expect(page.getByRole('button', { name: 'History', exact: true })).toHaveAttribute('aria-pressed', 'true');
  const rows = page.locator('#history tbody tr');
  const total = await rows.count();
  expect(total).toBeGreaterThan(12);
  const times = await rows.locator('td:nth-child(3)').allTextContents();
  expect(times).toEqual([...times].sort().reverse());
  const first = rows.last();
  await expect(first).toContainText('Proposed');
  await expect(first).toContainText('Store orders in SQLite');
  await expect(first).toContainText('Asha Rao');
  await expect(rows.filter({ hasText: 'Replaced' })).toContainText(/Superseded\s*Store orders in SQLite.*→\s+Use PostgreSQL for orders and payments/);
  await expect(rows.filter({ hasText: 'Replaced' }).locator('.head')).toHaveText([/Superseded/]);
  await expect(rows.locator('.head', { hasText: 'unconfirmed' })).toHaveCount(1);
  // Every row has its dot on the row's own line, and every decision has one head label.
  await expect(page.locator('#history .head')).toHaveCount(8);
  const geometry = await page.evaluate(() => {
    const centre = (e: Element) => { const b = e.getBoundingClientRect(); return [b.left + b.width / 2, b.top + b.height / 2]; };
    return { rows: [...document.querySelectorAll('#history tbody tr')].map((r) => centre(r)[1]),
      dots: [...document.querySelectorAll('#rails circle')].map(centre),
      rail: document.querySelector('#rails')!.getBoundingClientRect().right,
      text: Math.min(...[...document.querySelectorAll('#history td.what')].map((c) => c.getBoundingClientRect().left)) };
  });
  expect(geometry.dots.length).toBeGreaterThanOrEqual(total);
  for (const [x, y] of geometry.dots) {
    expect(geometry.rows.some((row) => Math.abs(row - y) < 1.5), 'dot at ' + y + ' sits on a row').toBe(true);
    expect(x).toBeLessThan(geometry.text);
  }
  expect(geometry.rail).toBeLessThanOrEqual(geometry.text + 1);
  await page.screenshot({ path: path.join(shots, 'history-light.png') });

  await rows.filter({ hasText: 'Replaced' }).click();
  await expect(page.locator('#panel h2')).toHaveText('Use PostgreSQL for orders and payments');
  await expect(page.locator('#history tr.selected').first()).toBeVisible();
  expect(await page.locator('#history tr.selected').count()).toBeLessThan(total);
  await expect(page.locator('#rails .rail.hot').first()).toBeAttached();
  await page.screenshot({ path: path.join(shots, 'history-selected.png') });

  await page.getByLabel('Filter decisions').fill('graphql');
  await expect(page.locator('#history tbody tr')).toHaveText([/Comment/, /Linked.*Offer GraphQL next to REST/, /Proposed/]);
  await page.getByLabel('Filter decisions').fill('zzzz');
  await expect(page.locator('#no-history')).toHaveText('Nothing matches the filter.');
  expect(problems).toEqual([]);
});

test('history view opens directly from the address and works in the dark and when empty', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'dark' });
  await page.goto(page_url('branch') + '#view=history');
  await expect(page.locator('#history tbody tr').first()).toBeVisible();
  await expect(page.locator('#stage')).toBeHidden();
  await expect(page.locator('#history tbody tr').first()).toContainText(/Carts live in Redis\s+conflicts with.*Redis is a cache only/);
  await page.locator('#history tbody tr').first().focus();
  await page.keyboard.press('Enter');
  await expect(page.locator('#history tr.selected').first()).toBeVisible();
  await page.screenshot({ path: path.join(shots, 'history-dark.png') });
  await page.goto(page_url('empty') + '#view=history');
  await expect(page.locator('#no-history')).toHaveText('No history yet.');
});
