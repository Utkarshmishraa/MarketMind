// T-231: reads the phone-access passcode from stdin (first line) and prints its salted scrypt hash record as JSON.
// Used by mia/scripts/web-access.sh; the passcode never appears on a command line, in a file or in a log.
import { hashPasscode, passcodeProblem } from '../lib/passcode.mjs';

let input = '';
process.stdin.setEncoding('utf8');
for await (const chunk of process.stdin) input += chunk;
const passcode = input.replace(/^﻿/, '').split(/\r?\n/)[0];
const problem = passcodeProblem(passcode);
if (problem) {
  console.error(problem);
  process.exit(2);
}
process.stdout.write(`${JSON.stringify(await hashPasscode(passcode), null, 2)}\n`);
