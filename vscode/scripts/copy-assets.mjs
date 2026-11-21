// The graph page is shared with the Python package; copy it in at build time.
import { copyFileSync, mkdirSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
mkdirSync(resolve(here, '../media'), { recursive: true });
copyFileSync(resolve(here, '../../src/decigraph/assets/graph.html'), resolve(here, '../media/graph.html'));
