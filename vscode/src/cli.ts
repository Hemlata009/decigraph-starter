import { execFile } from 'node:child_process';
import { splitCommand } from './model';

export class CliMissingError extends Error {}
export class CliError extends Error {}

// A click in the editor is a person acting, even when the editor was started from an agent's shell.
const AGENT_VARIABLES = ['CLAUDECODE', 'CURSOR_AGENT', 'DECIGRAPH_AGENT', 'DECIGRAPH_ACTOR', 'DECIGRAPH_ACTOR_NAME', 'DECIGRAPH_ROOT', 'CLAUDE_PROJECT_DIR'];

export class Cli {
  constructor(private readonly root: string, private readonly command: () => string) {}

  /** Run a decigraph command and parse its JSON output. */
  run<T>(args: string[], options: { json?: boolean } = {}): Promise<T> {
    const [program, ...prefix] = splitCommand(this.command() || 'decigraph');
    const env = { ...process.env };
    for (const name of AGENT_VARIABLES) { delete env[name]; }
    const full = [...prefix, ...args, '--root', this.root, ...(options.json === false ? [] : ['--json'])];
    return new Promise<T>((resolve, reject) => {
      execFile(program, full, { cwd: this.root, env, maxBuffer: 64 * 1024 * 1024, timeout: 60_000 }, (error, stdout, stderr) => {
        if (error && (error as NodeJS.ErrnoException).code === 'ENOENT') {
          reject(new CliMissingError('The DeciGraph command line was not found ("' + program + '"). Install it (pipx install decigraph-core) or set "decigraph.command" in Settings.'));
          return;
        }
        let parsed: unknown;
        try { parsed = JSON.parse(stdout); } catch { parsed = undefined; }
        if (error) {
          const message = (parsed as { error?: string } | undefined)?.error ?? (stderr.trim().replace(/^error:\s*/, '') || error.message);
          reject(new CliError(message));
          return;
        }
        if (parsed === undefined) {
          reject(new CliError('Unexpected output from decigraph ' + args[0]));
          return;
        }
        resolve(parsed as T);
      });
    });
  }
}
