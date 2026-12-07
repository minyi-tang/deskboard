// A stand-in for Pi, for tests/test_recall_tool.py: loads the extension the way
// Pi does (its default export, given the extension API), then calls the tool it
// registered. `exec` runs the command with no shell, as Pi's does.
//
//   node recall_tool_harness.mjs <extension> <json params> [fake stdout]
//
// With a third argument nothing is run: the tool gets that text as the output.

import { execFile } from "node:child_process";
import { pathToFileURL } from "node:url";

const [extension, params, canned] = process.argv.slice(2);
const tools = [];
const calls = [];
const pi = {
  registerTool: (tool) => tools.push(tool),
  exec(command, args, options = {}) {
    calls.push({ command, args, cwd: options.cwd, timeout: options.timeout });
    if (canned !== undefined) {
      return Promise.resolve({ stdout: canned, stderr: "", code: 0, killed: false });
    }
    const limits = { cwd: options.cwd, timeout: options.timeout };
    return new Promise((resolve) => {
      execFile(command, args, limits, (error, stdout, stderr) => {
        const code = error ? (typeof error.code === "number" ? error.code : 1) : 0;
        resolve({ stdout, stderr, code, killed: Boolean(error && error.killed) });
      });
    });
  },
};

const loaded = await import(pathToFileURL(extension).href);
loaded.default(pi);
const tool = tools[0];
const out = {
  registered: tools.map((t) => t.name),
  parameters: tool.parameters,
  annotations: tool.annotations,
};
try {
  out.result = await tool.execute("call-1", JSON.parse(params), undefined, undefined, {});
} catch (error) {
  out.error = String(error.message);
}
out.calls = calls;
process.stdout.write(JSON.stringify(out));
