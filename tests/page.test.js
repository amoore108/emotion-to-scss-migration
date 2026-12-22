// Opens index.html in a browser with made-up numbers. Run with: cd tests && npm ci && npm test
const {after, before, test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');

const root = path.join(__dirname, '..');
const areas = ['Components', 'Legacy', 'Next.js app', 'Pages', 'Other'];
const item = (component, status, more = {}) => ({
  path: `src/app/components/${component}`, component, area: 'Components', status, style_lines: status === 'Done' ? 0 : 10,
  lines_note: '', plan_note: '', reviews: [], converted: status === 'Done', ...more,
});
const components = [
  item('Finished', 'Done'),
  item('Half', 'Partly'),
  item('Whole', 'Emotion'),
  item('Stuck', 'Emotion', {plan_note: 'Blocked: renders Grid from legacy'}),
  item('Waiting', 'Emotion', {reviews: [{pull: 14321, effect: 'finishes', opened: '2026-12-12T09:00:00Z'}]}),
  item('Taken', 'Emotion', {reviews: [{pull: 14400, effect: 'starts', opened: '2026-12-15T09:00:00Z', draft: true}]}),
];
const week = (date, done, partly, emotion, more = {}) => {
  const counts = {done, partly, emotion, total: done + partly + emotion};
  return {week: date, date, ...counts, areas: Object.fromEntries(areas.map((area) => [area, counts])), started: 0, finished: 0, ...more};
};
// `lefts` is what's left to do at the end of each week up to Friday 18 December 2026.
const weeks = (...lefts) => lefts.map((left, i) => {
  const date = new Date(Date.UTC(2026, 11, 18 - 7 * (lefts.length - 1 - i))).toISOString().slice(0, 10);
  return week(date, 40 - left, 0, left);
});
const numbers = (history) => ({plan_readable: true, components, history});

let browser;
before(async () => { browser = await chromium.launch(); });
after(() => browser.close());

async function open(data, {url = 'https://dash.test/', ...options} = {}) {
  const context = await browser.newContext({viewport: {width: 1100, height: 900}, timezoneId: 'Europe/London', ...options});
  const page = await context.newPage();
  page.outside = []; page.errors = [];
  page.on('pageerror', (error) => page.errors.push(error.message));
  await page.clock.setFixedTime(new Date('2026-12-18T12:10:00Z'));
  await context.route('**/*', (route) => {
    const {origin, pathname} = new URL(route.request().url());
    if (origin !== 'https://dash.test') { page.outside.push(origin + pathname); return route.abort(); }
    if (pathname === '/') return route.fulfill({contentType: 'text/html', body: fs.readFileSync(path.join(root, 'index.html'), 'utf8')});
    if (pathname === '/api/data') return data ? route.fulfill({json: data}) : route.fulfill({status: 502, json: {}});
    if (pathname === '/api/checked') return route.fulfill({json: {checked_at: '2026-12-18T12:00:40Z'}});
    if (pathname.startsWith('/fonts/')) return route.fulfill({path: path.join(root, pathname)});
    return route.fulfill({contentType: 'text/javascript', body: ''});
  });
  await page.goto(url);
  await page.waitForSelector(data ? '#trend svg' : '#problem:not([hidden])');
  return page;
}
const falling = numbers(weeks(40, 36, 32, 28, 24, 20));

test('shows the numbers without loading anything from other sites', async () => {
  const page = await open(falling);
  assert.equal(await page.textContent('h1'), '50% of components and pages are fully on SCSS');
  assert.match(await page.textContent('p.pace'), /^About 5 more weeks to go, finishing around January 2027/);
  assert.deepEqual(await page.locator('.key small').allTextContents(), ['4 more this week', 'None started or finished this week', '4 fewer this week']);
  assert.match(await page.textContent('#checked'), /^Last checked today at 12:00\. Updates approximately every 30 minutes\.$/);
  assert.equal(await page.locator('.wall button').count(), components.length);
  assert.deepEqual(page.outside, []);
  assert.deepEqual(page.errors, []);
});

test('the chart marks round numbers, months and the estimated finish', async () => {
  const page = await open(falling);
  const labels = await page.locator('#trend svg text').allTextContents();
  assert.deepEqual(labels, ['0', '10', '20', '30', '40', 'Dec', 'Jan', 'Around January 2027', '20 left']);
  assert.equal(await page.locator('#trend .projection').count(), 1);
  await page.locator('#trend svg').scrollIntoViewIfNeeded();
  const box = await page.locator('#trend svg').boundingBox();
  await page.mouse.move(box.x + 40, box.y + 100);
  assert.equal(await page.textContent('#trend .tip'), '13 Nov40 left to do');
});

for (const [name, history] of Object.entries({
  'no progress for 8 weeks': weeks(30, 20, 20, 20, 20, 20, 20, 20, 20, 20),
  'more left than before': weeks(20, 20, 20, 20, 20, 25),
  'all done': weeks(20, 15, 10, 5, 2, 0),
  'only one week': weeks(20),
})) {
  test(`gives no estimate with ${name}`, async () => {
    const page = await open(numbers(history));
    assert.equal(await page.isVisible('p.pace'), false);
    assert.equal(await page.locator('#trend .projection').count(), 0);
    assert.doesNotMatch(await page.innerText('#trend'), /dashed line|NaN/);
    assert.doesNotMatch(await page.locator('#trend').innerHTML(), /NaN|Infinity/);
    assert.deepEqual(page.errors, []);
  });
}

test('a quiet spell slows the estimate rather than ending it', async () => {
  // 32 in the first 4 of the last 8 weeks, then none.
  const page = await open(numbers(weeks(40, 40, 32, 24, 16, 8, 8, 8, 8, 8)));
  assert.match(await page.textContent('p.pace'), /^About 2 more weeks to go, .* at the last 8 weeks' pace of about 4 a week\.$/);
});

test('the full list fits a phone without breaking names', async () => {
  const page = await open(falling, {viewport: {width: 393, height: 852}});
  await page.click('#list summary');
  const row = page.locator('#component-table tbody tr', {hasText: 'Stuck'});
  assert.equal((await row.innerText()).replace(/\s+/g, ' ').trim(), 'Stuck Emotion 10 lines Blocked: renders Grid from legacy');
  const [name, table] = await Promise.all([row.locator('td').first().boundingBox(), page.locator('#component-table').boundingBox()]);
  assert.equal(name.width, table.width);
  assert.equal(await page.getByRole('cell', {name: 'Stuck', exact: true}).count(), 1);
});

test('says so when the numbers cannot be loaded', async () => {
  const page = await open(null);
  assert.match(await page.textContent('#problem'), /Couldn't load the numbers/);
});

test('search finds names and pull requests, from the address too', async () => {
  const page = await open(falling, {url: 'https://dash.test/?q=14321'});
  const matches = () => page.locator('.wall .match').evaluateAll((all) => all.map((b) => b.__c.component));
  assert.deepEqual(await matches(), ['Waiting']);
  await page.fill('#find', 'half');
  assert.deepEqual(await matches(), ['Half']);
  assert.match(page.url(), /\?q=half$/);
  await page.press('#find', 'Escape');
  assert.deepEqual(await matches(), []);
});

test('a square opens links that suit its status', async () => {
  const page = await open(falling);
  const links = async (name) => {
    await page.locator('.wall button', {has: page.locator(`xpath=self::*[starts-with(@aria-label, "${name},")]`)}).click();
    const all = await page.locator('.menu a').evaluateAll((list) => list.map((a) => [a.textContent, a.href]));
    await page.keyboard.press('Escape');
    return all;
  };
  assert.deepEqual((await links('Finished')).map(([text]) => text), ['View code']);
  assert.equal((await links('Waiting'))[0][1], 'https://github.com/bbc/simorgh/pull/14321');
  assert.match((await links('Half'))[0][0], /^Complete migration/);
  const [text, href] = (await links('Stuck'))[0];
  assert.match(text, /^Migrate with/);
  const prompt = new URL(new URL(href).searchParams.get('open')).searchParams.get('prompt');
  assert.match(prompt, /marks this as blocked: renders Grid from legacy\./);
});

test('the mouse can move from a square to its links', async () => {
  const page = await open(falling);
  const card = page.locator('.card'), square = page.locator('.wall button').nth(1);
  const from = await square.boundingBox(), x = from.x + from.width / 2;
  // Pressing a link takes focus from this square, which shouldn't close the card.
  await page.locator('.wall button').first().focus();
  await page.mouse.move(x, from.y + from.height / 2);
  await page.waitForSelector('.card.live');
  assert.match((await card.locator('a').allTextContents())[0], /^Complete migration/);
  const link = await card.locator('a').last().boundingBox();
  // Slowly, so it crosses the gap.
  await page.mouse.move(x, link.y + link.height / 2, {steps: 80});
  assert.equal(await card.isVisible(), true);
  assert.equal(await page.evaluate(() => document.querySelector('.wall .on').__c.component), 'Half');
  const [opened] = await Promise.all([page.context().waitForEvent('page'), page.mouse.click(x, link.y + link.height / 2)]);
  await opened.close();
  assert.equal(await card.isVisible(), false);
  // Selecting the square puts the menu exactly where the card is.
  await page.mouse.move(0, 0);
  await square.hover();
  await page.waitForSelector('.card.live');
  const before = await card.boundingBox();
  await square.click();
  assert.deepEqual(await page.locator('.menu').boundingBox(), before);
  await page.keyboard.press('Escape');
  await page.mouse.move(0, 0);
  await square.hover();
  await page.waitForSelector('.card.live');
  await page.keyboard.press('Escape');
  assert.equal(await card.isVisible(), false);
  assert.deepEqual(page.errors, []);
});

test('the card is never in the way or slipped past', async () => {
  // Enough squares for several rows.
  const many = Array.from({length: 120}, (_, i) => item(`Many${i}`, 'Emotion'));
  const page = await open({...falling, components: many});
  const boxes = await page.locator('.wall button').evaluateAll((all) => all.map((b) => b.getBoundingClientRect()).map((r) => ({x: r.x + r.width / 2, y: r.y + r.height / 2})));
  const start = boxes[10], on = () => page.evaluate(() => document.querySelector('.wall .on')?.__c.component);
  // Record every card shown while the mouse passes over without stopping.
  await page.evaluate(() => {
    window.shown = 0;
    new MutationObserver(() => { if (!document.querySelector('.card').hidden) window.shown++; }).observe(document.querySelector('.card'), {attributes: true});
  });
  await page.mouse.move(start.x, start.y);
  await page.mouse.move(start.x, start.y + 62, {steps: 6});
  await page.mouse.move(0, 0);
  assert.equal(await page.evaluate(() => window.shown), 0);
  // As soon as a card can be seen, moving down goes into it.
  await page.mouse.move(start.x, start.y);
  await page.waitForSelector('.card', {state: 'visible'});
  await page.mouse.move(start.x, start.y + 40, {steps: 8});
  assert.equal(await on(), 'Many10');
  await page.mouse.move(0, 0);
  // At an angle, over the corner of the next square.
  await page.mouse.move(start.x, start.y);
  await page.waitForSelector('.card.live');
  await page.mouse.move(start.x + 40, start.y + 30, {steps: 10});
  await page.waitForTimeout(250);
  assert.equal(await on(), 'Many10');
  await page.mouse.move(0, 0);
  // Sideways still changes it.
  await page.mouse.move(start.x, start.y);
  await page.waitForSelector('.card.live');
  await page.mouse.move(boxes[11].x, start.y, {steps: 8});
  assert.equal(await on(), 'Many11');
  assert.deepEqual(page.errors, []);
});

for (const colorScheme of ['light', 'dark']) {
  test(`has no accessibility problems axe can find in ${colorScheme} mode`, async () => {
    const page = await open(falling, {colorScheme});
    await page.click('#list summary');
    await page.addScriptTag({content: fs.readFileSync(require.resolve('axe-core/axe.min.js'), 'utf8')});
    const found = await page.evaluate(async () => (await axe.run()).violations.map((v) => `${v.id}: ${v.nodes[0].html}`));
    assert.deepEqual(found, []);
  });
}

test('month labels do not touch on a phone when the finish is far off', async () => {
  const page = await open(numbers(weeks(40, 40, 39, 39, 39, 39)), {viewport: {width: 393, height: 852}});
  const edges = await page.locator('#trend svg text[text-anchor=middle]').evaluateAll((all) => all.map((t) => t.getBoundingClientRect()).map((r) => [r.left, r.right]));
  assert.ok(edges.length > 1);
  edges.slice(1).forEach(([left], i) => assert.ok(left > edges[i][1] + 4));
});

test('the search placeholder is not cut off', async () => {
  for (const width of [320, 1100]) {
    const page = await open(falling, {viewport: {width, height: 800}});
    const spare = await page.evaluate(async () => {
      await document.fonts.ready;
      const box = document.getElementById('find'), style = getComputedStyle(box), pen = document.createElement('canvas').getContext('2d');
      pen.font = style.font;
      return box.offsetWidth - 2 - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight) - pen.measureText(box.placeholder).width;
    });
    assert.ok(spare >= 0, `${spare}px spare at ${width}px`);
  }
});

test('says how long pull requests have been open', async () => {
  const page = await open(falling);
  assert.match(await page.textContent('.review-note'), /1 in review\. The oldest pull request has been open for 6 days\.$/);
  await page.click('.wall .reviewing');
  assert.match(await page.textContent('.menu'), /In review: finishes the migrationOpen for 6 days/);
  const ages = {'2026-12-18T09:00:00Z': 'less than a day', '2026-12-17T09:00:00Z': '1 day', '2026-12-05T09:00:00Z': '13 days',
    '2026-12-04T09:00:00Z': '2 weeks', '2026-10-19T09:00:00Z': '8 weeks', '2026-10-18T09:00:00Z': '2 months'};
  assert.deepEqual(await page.evaluate((all) => all.map((t) => age(t)), Object.keys(ages)), Object.values(ages));
});

test('marks components with a draft as being worked on, not in review', async () => {
  const page = await open(falling);
  assert.equal(await page.locator('.wall .working').count(), 1);
  assert.match(await page.textContent('#working'), /^1 being worked on\./);
  assert.match(await page.textContent('.review-note'), /^1 in review\./);
  await page.click('.wall .working');
  assert.match(await page.textContent('.menu'), /Being worked onDraft open for 3 days/);
  assert.deepEqual(await page.locator('.menu a').allTextContents(), ['View draft pull request #14400', 'View code']);
  const none = await open({...falling, components: components.filter((c) => c.component !== 'Taken')});
  assert.equal(await none.isVisible('#working'), false);
});

test('leaves out how long when it is not known', async () => {
  const review = components.find((c) => c.component === 'Waiting'), rest = components.filter((c) => c !== review);
  const page = await open({...falling, components: [...rest, {...review, reviews: [{pull: 14321, effect: 'finishes'}]}]});
  assert.match(await page.textContent('.review-note'), /1 in review\.$/);
  await page.click('.wall .reviewing');
  assert.match(await page.textContent('.menu'), /In review: finishes the migrationView/);
});

test('fits a narrow phone', async () => {
  const page = await open(falling, {viewport: {width: 320, height: 700}});
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 320);
});
