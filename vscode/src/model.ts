// Pure functions: no dependency on the vscode module, so they can be unit tested with plain Node.

export interface Brief {
  id: string;
  short_id: string;
  title: string;
  status: string;
  summary: string;
  paths: string[];
  proposed_by: string | null;
  decided_by: string | null;
  decided_at: string | null;
  approvals: number;
  needs_human_confirmation: boolean;
  matched?: string;
}

export interface Segment {
  start: number;
  end: number;
  commit: string | null;
  author: string;
  email: string;
  date: string;
  summary: string;
  decisions: Brief[];
  unresolved: string[];
}

export interface FileTrace {
  path: string;
  tracked: boolean;
  file_decisions: Brief[];
  segments: Segment[];
}

export interface StatusPayload {
  you: string | null;
  counts: Record<string, number>;
  required_approvals: number;
  awaiting_your_approval: Brief[];
  proposed: Brief[];
  awaiting_human_confirmation: Brief[];
  problems: { code: string; severity: string; message: string }[];
}

export interface Group {
  label: string;
  expanded: boolean;
  items: Brief[];
}

/** The blame segment covering a 1-based line, if a decision is recorded for it. */
export function segmentAt(trace: FileTrace | undefined, line: number): Segment | undefined {
  return trace?.segments.find((segment) => segment.start <= line && line <= segment.end);
}

export function statusLabel(decision: Brief): string {
  return decision.needs_human_confirmation ? decision.status + ' by an agent, not confirmed' : decision.status;
}

export function person(label: string | null | undefined): string {
  if (!label) { return 'unknown'; }
  const split = label.indexOf(':');
  if (split < 0) { return label; }
  return label.slice(split + 1) + (label.slice(0, split) === 'agent' ? ' (agent)' : '');
}

/** Text shown at the end of the current line, in the style of inline blame. */
export function lineAnnotation(trace: FileTrace | undefined, line: number): string | undefined {
  const segment = segmentAt(trace, line);
  if (!segment || segment.decisions.length === 0) { return undefined; }
  const [first, ...rest] = segment.decisions;
  const more = rest.length ? ' +' + rest.length + ' more' : '';
  const flag = first.needs_human_confirmation ? ' (agent, unconfirmed)' : first.status === 'accepted' ? '' : ' (' + first.status + ')';
  return 'Decision: ' + first.title + flag + more + ' · ' + segment.author;
}

export function codeLensTitle(trace: FileTrace | undefined): string | undefined {
  const count = trace?.file_decisions.length ?? 0;
  if (!count) { return undefined; }
  return count === 1 ? '1 decision governs this file: ' + trace!.file_decisions[0].title : count + ' decisions govern this file';
}

function commandLink(text: string, command: string, argument: string): string {
  return '[' + text + '](command:' + command + '?' + encodeURIComponent(JSON.stringify([argument])) + ')';
}

function escapeMarkdown(text: string): string {
  return text.replace(/[\\`*_{}\[\]<>#|]/g, '\\$&');
}

export function decisionMarkdown(decision: Brief): string {
  const who = decision.decided_by ? 'decided by ' + person(decision.decided_by) : 'proposed by ' + person(decision.proposed_by);
  const date = decision.decided_at ? ' on ' + decision.decided_at.slice(0, 10) : '';
  return '**' + escapeMarkdown(decision.title) + '** — ' + statusLabel(decision) + '  \n'
    + escapeMarkdown(decision.summary) + '  \n'
    + '*' + escapeMarkdown(who + date) + '* · ' + commandLink('Details', 'decigraph.showDecision', decision.id)
    + ' · ' + commandLink('Record', 'decigraph.openRecord', decision.id);
}

/** Hover text for a 1-based line: decisions on its commit first, then those covering the file. */
export function hoverMarkdown(trace: FileTrace | undefined, line: number): string | undefined {
  if (!trace) { return undefined; }
  const segment = segmentAt(trace, line);
  const onLine = segment?.decisions ?? [];
  if (!segment || onLine.length === 0) { return undefined; }
  const onLineIds = new Set(onLine.map((decision) => decision.id));
  const onFile = trace.file_decisions.filter((decision) => !onLineIds.has(decision.id));
  const parts: string[] = ['**Why this line** — changed in `' + (segment.commit ?? '').slice(0, 8) + '`'
    + ' by ' + escapeMarkdown(segment.author) + (segment.date ? ' on ' + segment.date.slice(0, 10) : '') + ': '
    + escapeMarkdown(segment.summary)];
  parts.push(...onLine.map(decisionMarkdown));
  if (onFile.length) {
    parts.push('**Also governing this file**');
    parts.push(...onFile.map(decisionMarkdown));
  }
  return parts.join('\n\n');
}

/** Tree groups, with what needs the reader's attention first. */
export function treeGroups(status: StatusPayload | undefined, all: Brief[]): Group[] {
  const groups: Group[] = [];
  const waiting = status?.awaiting_your_approval ?? [];
  const unconfirmed = status?.awaiting_human_confirmation ?? [];
  if (waiting.length) { groups.push({ label: 'Waiting for you', expanded: true, items: waiting }); }
  if (unconfirmed.length) { groups.push({ label: 'Agent decisions to confirm', expanded: true, items: unconfirmed }); }
  const waitingIds = new Set(waiting.map((decision) => decision.id));
  const byStatus = (name: string) => all.filter((decision) => decision.status === name);
  const others = byStatus('proposed').filter((decision) => !waitingIds.has(decision.id));
  if (others.length) { groups.push({ label: 'Proposed, waiting for others', expanded: true, items: others }); }
  for (const [name, label, expanded] of [['accepted', 'Accepted', true], ['rejected', 'Rejected', false],
    ['deprecated', 'Deprecated', false], ['superseded', 'Superseded', false]] as const) {
    const items = byStatus(name);
    if (items.length) { groups.push({ label, expanded, items }); }
  }
  return groups;
}

export function contextValue(decision: Brief, waitingForYou: boolean): string {
  const parts = ['decision'];
  if (decision.status === 'proposed' && waitingForYou) { parts.push('proposed'); }
  if (decision.needs_human_confirmation) { parts.push('unconfirmed'); }
  return parts.join('.');
}

/** A repository-relative path, or undefined when the target would leave the repository. */
export function insideRoot(target: string, separator = '/'): string | undefined {
  const parts: string[] = [];
  for (const part of target.split(/[\\/]/)) {
    if (part === '' || part === '.') { continue; }
    if (part === '..') { return undefined; }
    parts.push(part);
  }
  if (/^([a-zA-Z]:|[\\/])/.test(target) || parts.length === 0) { return undefined; }
  return parts.join(separator);
}

/** Split a configured command line into program and arguments, honouring quotes. */
export function splitCommand(command: string): string[] {
  const parts: string[] = [];
  const pattern = /"([^"]*)"|'([^']*)'|(\S+)/g;
  let match: RegExpExecArray | null;
  while ((match = pattern.exec(command)) !== null) {
    parts.push(match[1] ?? match[2] ?? match[3]);
  }
  return parts;
}

export function statusBarText(status: StatusPayload | undefined): string {
  if (!status) { return '$(type-hierarchy) Decisions'; }
  const accepted = status.counts.accepted ?? 0;
  const todo = status.awaiting_your_approval.length + status.awaiting_human_confirmation.length;
  return '$(type-hierarchy) ' + accepted + (todo ? ' · ' + todo + ' to review' : '');
}
