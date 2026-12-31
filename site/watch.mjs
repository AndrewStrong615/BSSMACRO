// Puts the tracker's page (bssmacro/web) beside the download page, for the wrangler.jsonc at the top.
import { cpSync, rmSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const at = (path) => fileURLToPath(new URL(path, import.meta.url));
rmSync(at('../docs/watch'), { recursive: true, force: true });
cpSync(at('../bssmacro/web'), at('../docs/watch'), { recursive: true });
