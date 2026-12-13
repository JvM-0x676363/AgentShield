import { expect, test } from "claude-code/testing";

// 2026-12-13 15:00 UTC: three hours after the base record below.
const NOW = Date.parse("2026-12-13T15:00:00Z");
const STATE_PATH = "/home/test/.git-hooks/last-scan.json";
const UNAVAILABLE = "No validated local scan state is available.";

function record(overrides: Record<string, unknown> = {}) {
  return {
    schema_version: 1,
    event: "result",
    runner: "agent-shield-scan",
    status: "clean",
    timestamp_utc: "2026-12-13T12:00:00Z",
    duration_ms: 1234,
    scope: "staged",
    scanners: [
      { scanner: "gitleaks", status: "clean", scanner_exit_code: 0 },
      { scanner: "trivy", status: "clean", detail: "config=clean" },
    ],
    ...overrides,
  };
}

async function mountPanel($: any) {
  return $.ui.mount({
    plugin: "agentshield-security-posture",
    surface: "terminal",
    component: "Pane",
    requestId: "agentshield-security",
    props: {
      title: "AgentShield",
      isFocused: false,
      bodyColumns: 80,
      placement: "dock",
      scroll: { offset: 0, bodyRows: 30 },
      view: {},
    },
  } as any);
}

let readPaths: string[] = [];

// Nothing sits beneath the plugin in a test: these hooks stand for the engine.
function serve(on: any, raw: string) {
  readPaths = [];
  on("session.start", (_$: any, event: any) => ({ cwd: event.cwd }));
  on("command.register", () => ({ value: { command: "agentshield" } }));
  on("ui.open", () => ({ value: { isPlaced: true } }));
  on("clock.now", () => ({ value: NOW }));
  on("env.get", (_$: any, event: any) => ({
    value: event.name === "HOME" ? "/home/test" : undefined,
  }));
  on("fs.read", (_$: any, event: any) => {
    readPaths.push(event.path);
    return { value: raw };
  });
}

// Opens the panel and checks that it read the fixed state file, once.
async function open($: any, on: any, raw: string) {
  serve(on, raw);
  await $.session.start({ cwd: "/", surface: "terminal", isInteractive: true });
  await $.command.run({ command: "agentshield", args: "" });
  expect(readPaths).toEqual([STATE_PATH]);
  return mountPanel($);
}

async function expectText(ui: any, text: string) {
  expect(await ui.find({ type: "Text", text })).toBeDefined();
}

test("renders a clean record with its badge, age, scope and duration", async ($: any, on: any) => {
  const ui = await open($, on, JSON.stringify(record()));
  await expectText(ui, " ✔ CLEAN ");
  await expectText(ui, "Last scan 2026-12-13 12:00 UTC · 3 h ago · staged files · 1.2 s");
  await expectText(ui, "✔ gitleaks: clean");
  await expectText(ui, "✔ trivy: clean");
  await expectText(ui, "  ✔ config: clean");
  expect(await ui.find({ type: "Text", text: /older than 7 days/ })).toBeUndefined();
  await ui.unmount();
});

test("splits Trivy findings into config and dependencies", async ($: any, on: any) => {
  const state = record({
    status: "findings",
    scanners: [
      { scanner: "gitleaks", status: "clean", scanner_exit_code: 0 },
      { scanner: "trivy", status: "findings", detail: "config=clean,dependencies=findings" },
    ],
  });
  const ui = await open($, on, JSON.stringify(state));
  await expectText(ui, " ✖ FINDINGS ");
  await expectText(ui, "✖ trivy: findings");
  await expectText(ui, "  ✔ config: clean");
  await expectText(ui, "  ✖ dependencies: findings");
  await expectText(ui, "Run agent-shield-scan in the repository to see the findings.");
  await ui.unmount();
});

test("shows a Trivy run with nothing to scan as not applicable", async ($: any, on: any) => {
  const state = record({
    scanners: [
      { scanner: "gitleaks", status: "clean", scanner_exit_code: 0 },
      { scanner: "trivy", status: "not_applicable", detail: "no_iac_or_dependency_files_staged" },
    ],
  });
  const ui = await open($, on, JSON.stringify(state));
  await expectText(ui, "– trivy: not applicable");
  await expectText(ui, "  No IaC or dependency file in this commit.");
  expect(await ui.find({ type: "Text", text: "trivy: not recorded" })).toBeUndefined();
  await ui.unmount();
});

test("gives the reason and next step for a blocked scanner", async ($: any, on: any) => {
  const state = record({
    status: "environment_blocked",
    scanners: [
      { scanner: "gitleaks", status: "environment_blocked", detail: "binary_not_found" },
      { scanner: "trivy", status: "environment_blocked", scanner_exit_code: 3 },
    ],
  });
  const ui = await open($, on, JSON.stringify(state));
  await expectText(ui, " ⚠ BLOCKED ");
  await expectText(ui, "⚠ gitleaks: blocked");
  await expectText(ui, "  Not installed. Install it with the AgentShield scanner tools step.");
  await expectText(ui, "  The scanner did not finish (exit 3).");
  await ui.unmount();
});

test("never copies an unrecognized value to the screen", async ($: any, on: any) => {
  const state = record({
    scope: "/home/secret-scope",
    duration_ms: "secret-duration",
    scanners: [
      { scanner: "gitleaks", status: "clean", detail: "/home/secret-path token=secret-value" },
      { scanner: "trivy", status: "clean", detail: "config=clean,secret-part=findings" },
    ],
  });
  const ui = await open($, on, JSON.stringify(state));
  expect(await ui.findAll({ type: "Text", text: /secret/ })).toHaveLength(0);
  expect(await ui.findAll({ type: "Text", text: "  Detail not recognized." })).toHaveLength(2);
  await expectText(ui, "Last scan 2026-12-13 12:00 UTC · 3 h ago");
  await ui.unmount();
});

test("warns when the scan is older than 7 days", async ($: any, on: any) => {
  const ui = await open($, on, JSON.stringify(record({ timestamp_utc: "2026-12-03T15:00:00Z" })));
  await expectText(ui, "⚠ This scan is older than 7 days.");
  await expectText(ui, "Last scan 2026-12-03 15:00 UTC · 10 d ago · staged files · 1.2 s");
  await ui.unmount();
});

test("fails closed for malformed state", async ($: any, on: any) => {
  const ui = await open($, on, "not-json");
  await expectText(ui, UNAVAILABLE);
  await ui.unmount();
});

test("fails closed for a record from another runner", async ($: any, on: any) => {
  const ui = await open($, on, JSON.stringify(record({ runner: "other" })));
  await expectText(ui, UNAVAILABLE);
  await ui.unmount();
});

test("fails closed for oversized state", async ($: any, on: any) => {
  // A valid record, so only the 8 KiB cap can refuse it.
  const ui = await open($, on, JSON.stringify(record({ padding: "x".repeat(8192) })));
  await expectText(ui, UNAVAILABLE);
  await ui.unmount();
});
