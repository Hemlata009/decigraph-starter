import { execFileSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import * as path from 'node:path';
import { runTests } from '@vscode/test-electron';

// Builds the demo repository, points the extension at this checkout's CLI, and runs the suite in a real VS Code.
async function main(): Promise<void> {
  const extensionDevelopmentPath = path.resolve(__dirname, '../../..');
  const repo = path.resolve(extensionDevelopmentPath, '..');
  const python = process.env.DECIGRAPH_PYTHON || path.join(repo, '.venv', 'bin', 'python');
  const work = mkdtempSync(path.join(tmpdir(), 'decigraph-vscode-'));
  execFileSync(python, [path.join(repo, 'demo', 'build_demo.py'), work], { stdio: 'inherit' });
  const workspace = path.join(work, 'shop-api');
  mkdirSync(path.join(workspace, '.vscode'), { recursive: true });
  writeFileSync(path.join(workspace, '.vscode', 'settings.json'), JSON.stringify({ 'decigraph.command': '"' + python + '" -m decigraph' }));
  // Run as if the editor had been started from an agent's shell: the extension must still act as the person.
  process.env.CLAUDECODE = '1';
  await runTests({
    extensionDevelopmentPath,
    extensionTestsPath: path.resolve(__dirname, './index'),
    launchArgs: [workspace, '--disable-extensions', '--disable-workspace-trust', '--user-data-dir', path.join(work, 'user-data')],
    extensionTestsEnv: { DECIGRAPH_TEST_WORKSPACE: workspace, DECIGRAPH_PYTHON: python },
  });
}

main().catch((error) => { console.error(error); process.exit(1); });
