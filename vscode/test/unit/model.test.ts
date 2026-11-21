import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  Brief, FileTrace, StatusPayload, codeLensTitle, contextValue, decisionMarkdown, hoverMarkdown, lineAnnotation,
  insideRoot, person, segmentAt, splitCommand, statusBarText, treeGroups,
} from '../../src/model';

const brief = (title: string, extra: Partial<Brief> = {}): Brief => ({
  id: 'dec_' + title.toLowerCase().replace(/[^a-z]/g, '').padEnd(32, '0').slice(0, 32), short_id: 'dec_12345678', title,
  status: 'accepted', summary: 'Summary of ' + title, paths: [], proposed_by: 'human:asha@x.io', decided_by: 'human:asha@x.io',
  decided_at: '2026-10-05T10:00:00+00:00', approvals: 1, needs_human_confirmation: false, ...extra,
});

const retry = brief('Retry with backoff', { needs_human_confirmation: true, decided_by: 'agent:claude-code' });
const keys = brief('Idempotency keys');
const store = brief('Use PostgreSQL');
const trace: FileTrace = {
  path: 'src/pay.py', tracked: true, file_decisions: [store, keys],
  segments: [{ start: 5, end: 9, commit: 'abcdef1234567890', author: 'Ben Okoro', email: 'ben@x.io', date: '2026-10-05T10:00:00+00:00',
    summary: 'Retry the provider', decisions: [retry, keys], unresolved: [] }],
};

test('segmentAt finds the segment covering a line, inclusive at both ends', () => {
  assert.equal(segmentAt(trace, 4), undefined);
  assert.equal(segmentAt(trace, 5)?.commit, 'abcdef1234567890');
  assert.equal(segmentAt(trace, 9)?.commit, 'abcdef1234567890');
  assert.equal(segmentAt(trace, 10), undefined);
  assert.equal(segmentAt(undefined, 1), undefined);
});

test('lineAnnotation names the first decision, flags agent decisions and counts the rest', () => {
  assert.equal(lineAnnotation(trace, 6), 'Decision: Retry with backoff (agent, unconfirmed) +1 more · Ben Okoro');
  assert.equal(lineAnnotation(trace, 1), undefined);
  const one: FileTrace = { ...trace, segments: [{ ...trace.segments[0], decisions: [brief('Old way', { status: 'superseded' })] }] };
  assert.equal(lineAnnotation(one, 6), 'Decision: Old way (superseded) · Ben Okoro');
});

test('codeLensTitle counts the decisions covering the file', () => {
  assert.equal(codeLensTitle(trace), '2 decisions govern this file');
  assert.equal(codeLensTitle({ ...trace, file_decisions: [store] }), '1 decision governs this file: Use PostgreSQL');
  assert.equal(codeLensTitle({ ...trace, file_decisions: [] }), undefined);
});

test('hoverMarkdown explains the line, then the rest of the file, without repeating a decision', () => {
  const text = hoverMarkdown(trace, 6)!;
  assert.match(text, /^\*\*Why this line\*\* — changed in `abcdef12` by Ben Okoro on 2026-10-05: Retry the provider/);
  assert.ok(text.indexOf('Retry with backoff') < text.indexOf('**Also governing this file**'));
  assert.equal(text.split('**Idempotency keys**').length - 1, 1);
  assert.ok(text.includes('accepted by an agent, not confirmed'));
  assert.ok(text.includes('decided by claude-code (agent) on 2026-10-05'));
  assert.equal(hoverMarkdown(trace, 1), undefined);
  assert.equal(hoverMarkdown(undefined, 1), undefined);
});

test('decision text cannot inject markdown or commands', () => {
  const nasty = decisionMarkdown(brief('[x](command:evil) *bold* `code`', { summary: '<img src=x> | # heading' }));
  assert.ok(!nasty.includes('[x](command:evil)'));
  assert.ok(nasty.includes('\\[x\\]'));
  assert.ok(nasty.includes('\\<img src=x\\>'));
  const link = nasty.match(/\(command:decigraph\.showDecision\?([^)]+)\)/)!;
  assert.deepEqual(JSON.parse(decodeURIComponent(link[1])), [brief('[x](command:evil) *bold* `code`').id]);
});

test('treeGroups puts what needs attention first and never lists a proposal twice', () => {
  const mine = brief('Offer GraphQL', { status: 'proposed' });
  const theirs = brief('Merge with a CRDT', { status: 'proposed' });
  const gone = brief('Use SQLite', { status: 'superseded' });
  const status: StatusPayload = { you: 'human:ben@x.io', counts: { accepted: 3 }, required_approvals: 1,
    awaiting_your_approval: [mine], proposed: [mine, theirs], awaiting_human_confirmation: [retry], problems: [] };
  const groups = treeGroups(status, [store, keys, retry, mine, theirs, gone]);
  assert.deepEqual(groups.map((group) => [group.label, group.items.length, group.expanded]), [
    ['Waiting for you', 1, true], ['Agent decisions to confirm', 1, true], ['Proposed, waiting for others', 1, true],
    ['Accepted', 3, true], ['Superseded', 1, false]]);
  assert.deepEqual(treeGroups(undefined, []), []);
  assert.equal(contextValue(mine, true), 'decision.proposed');
  assert.equal(contextValue(theirs, false), 'decision');
  assert.equal(contextValue(retry, false), 'decision.unconfirmed');
  assert.equal(statusBarText(status), '$(type-hierarchy) 3 · 2 to review');
  assert.equal(statusBarText(undefined), '$(type-hierarchy) Decisions');
});

test('insideRoot refuses anything that would leave the repository', () => {
  assert.equal(insideRoot('src/shop/db.py'), 'src/shop/db.py');
  assert.equal(insideRoot('./src//shop/'), 'src/shop');
  assert.equal(insideRoot('src\\win\\a.py'), 'src/win/a.py');
  for (const bad of ['../../.ssh/config', 'src/../../etc/passwd', '/etc/passwd', 'C:\\Windows\\system.ini', '\\\\server\\share', '', '.']) {
    assert.equal(insideRoot(bad), undefined, bad);
  }
});

test('helpers', () => {
  assert.equal(person('agent:claude-code'), 'claude-code (agent)');
  assert.equal(person('human:asha@x.io'), 'asha@x.io');
  assert.equal(person(null), 'unknown');
  assert.deepEqual(splitCommand('decigraph'), ['decigraph']);
  assert.deepEqual(splitCommand('"/path with space/python" -m decigraph'), ['/path with space/python', '-m', 'decigraph']);
  assert.deepEqual(splitCommand("uvx --from 'decigraph-core' decigraph"), ['uvx', '--from', 'decigraph-core', 'decigraph']);
});
