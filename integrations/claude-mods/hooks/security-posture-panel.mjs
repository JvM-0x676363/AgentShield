const MAX_STATE_BYTES = 8192;
const PANE_ID = "agentshield-security";
const STATE_SUFFIX = "/.git-hooks/last-scan.json";
const STALE_AFTER_MS = 7 * 24 * 60 * 60 * 1000;
const OVERALL_STATES = new Set(["clean", "findings", "environment_blocked"]);
const SCANNER_STATES = new Set(["clean", "findings", "environment_blocked", "not_applicable"]);
const SCANNER_NAMES = ["gitleaks", "trivy"];
const TRIVY_PARTS = new Set(["config", "dependencies"]);
const PART_STATES = new Set(["clean", "findings", "environment_blocked"]);

// Every text the panel shows comes from these tables. A value the scanner
// writes is only a key into them; it is never copied to the screen.
// The icons have no emoji form, so a terminal draws them in the text color.
// Named colors: the theme's success color was unreadable on the grey pane.
const BADGES = {
  clean: { icon: "✓", label: "clean", color: "green" },
  findings: { icon: "✗", label: "findings", color: "red" },
  environment_blocked: { icon: "!", label: "blocked", color: "yellow" },
  not_applicable: { icon: "–", label: "not applicable", color: "inactive" },
};

const SCOPES = { staged: "staged files", repository: "whole repository" };

const DETAIL_NOTES = {
  binary_not_found: "Not installed. Install it with the AgentShield scanner tools step.",
  config_not_found: "Gitleaks configuration missing. Re-run the AgentShield installer.",
  no_iac_or_dependency_files_staged: "No IaC or dependency file in this commit.",
};

const UNRECOGNIZED = "Detail not recognized.";
const FINDINGS_NEXT_STEP = "Run agent-shield-scan in the repository to see the findings.";

function parseTimestamp(timestamp) {
  if (typeof timestamp !== "string" || timestamp.length > 40) return null;
  const parsed = new Date(timestamp);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

function formatTimestamp(date) {
  return date.toISOString().slice(0, 16).replace("T", " ") + " UTC";
}

function formatAge(ms) {
  const minutes = Math.floor(ms / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 90) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return `${hours} h ago`;
  return `${Math.floor(hours / 24)} d ago`;
}

function formatDuration(ms) {
  if (!Number.isInteger(ms) || ms < 0 || ms > 86400000) return null;
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

// Trivy writes "config=<state>,dependencies=<state>". Each part must be a
// known name with a known state, or the whole detail is not recognized.
function parseTrivyParts(detail) {
  if (typeof detail !== "string" || detail.length > 80 || !detail.includes("=")) return null;
  const parts = [];
  for (const pair of detail.split(",")) {
    const [name, state, extra] = pair.split("=");
    if (extra !== undefined || !TRIVY_PARTS.has(name) || !PART_STATES.has(state)) return null;
    if (parts.some((part) => part.name === name)) return null;
    parts.push({ name, state });
  }
  return parts;
}

function parseScanner(item) {
  const scanner = { status: item.status, parts: [], note: null };
  const detail = item.detail;
  if (detail === undefined) {
    const code = item.scanner_exit_code;
    if (item.status === "environment_blocked") {
      scanner.note = Number.isInteger(code) && code >= 0 && code <= 255
        ? `The scanner did not finish (exit ${code}).`
        : "The scanner did not finish.";
    }
    return scanner;
  }
  if (Object.prototype.hasOwnProperty.call(DETAIL_NOTES, detail)) {
    scanner.note = DETAIL_NOTES[detail];
    return scanner;
  }
  const parts = item.scanner === "trivy" ? parseTrivyParts(detail) : null;
  if (parts) scanner.parts = parts;
  else scanner.note = UNRECOGNIZED;
  return scanner;
}

function parseScanState(raw, nowMs) {
  if (typeof raw !== "string" || new TextEncoder().encode(raw).length > MAX_STATE_BYTES) {
    return null;
  }

  try {
    const value = JSON.parse(raw);
    if (
      value?.schema_version !== 1 ||
      value.runner !== "agent-shield-scan" ||
      !OVERALL_STATES.has(value.status)
    ) {
      return null;
    }

    const scanners = new Map();
    for (const item of Array.isArray(value.scanners) ? value.scanners : []) {
      if (SCANNER_NAMES.includes(item?.scanner) && SCANNER_STATES.has(item?.status)) {
        scanners.set(item.scanner, parseScanner(item));
      }
    }

    const when = parseTimestamp(value.timestamp_utc);
    const ageMs = when && Number.isFinite(nowMs) ? nowMs - when.getTime() : null;
    return {
      status: value.status,
      timestamp: when ? formatTimestamp(when) : null,
      age: ageMs !== null && ageMs >= 0 ? formatAge(ageMs) : null,
      isStale: ageMs !== null && ageMs > STALE_AFTER_MS,
      scope: Object.prototype.hasOwnProperty.call(SCOPES, value.scope) ? SCOPES[value.scope] : null,
      duration: formatDuration(value.duration_ms),
      scanners,
    };
  } catch {
    return null;
  }
}

async function readScanState($) {
  try {
    const home = (await $.env.get("HOME")) || (await $.env.get("USERPROFILE"));
    if (typeof home !== "string" || home.length === 0 || home.length > 4096) {
      return null;
    }

    const path = home.replace(/[\\/]+$/, "") + STATE_SUFFIX;
    const raw = await $.fs.read(path);
    return parseScanState(raw, await $.clock.now());
  } catch {
    return null;
  }
}

function renderScanner(Box, Text, name, scanner) {
  if (!scanner) {
    return Box({
      flexDirection: "column",
      borderStyle: "round",
      borderColor: "inactive",
      paddingX: 1,
      children: [Text({ dimColor: true, children: `${name}: not recorded` })],
    });
  }

  const badge = BADGES[scanner.status];
  const lines = [Text({ color: badge.color, bold: true, children: `${badge.icon} ${name}: ${badge.label}` })];
  for (const part of scanner.parts) {
    const partBadge = BADGES[part.state];
    lines.push(Text({ color: partBadge.color, children: `  ${partBadge.icon} ${part.name}: ${partBadge.label}` }));
  }
  if (scanner.note) lines.push(Text({ dimColor: true, children: `  ${scanner.note}` }));

  return Box({
    flexDirection: "column",
    borderStyle: "round",
    borderColor: badge.color,
    paddingX: 1,
    children: lines,
  });
}

export function register(on) {
  let panelState = null;

  on("session.start", async ($, event, next) => {
    await $.command.register({
      name: "agentshield",
      description: "Open the local AgentShield scan panel",
    });
    return next(event);
  });

  on("command.run", { command: "agentshield" }, async ($) => {
    panelState = await readScanState($);
    await $.ui.open({ id: PANE_ID, title: "AgentShield", closeOnEscape: true });
    return {};
  });

  on("ui.render", { component: "Pane" }, async ($, event, next) => {
    if (event.requestId !== PANE_ID) return next(event);

    const { Box, Text } = $.ui.resolve(event);
    if (!panelState) {
      return Box({
        flexDirection: "column",
        children: [
          Text({ bold: true, children: "AgentShield" }),
          Text({ dimColor: true, children: "No validated local scan state is available." }),
          Text({ dimColor: true, children: "Run /agentshield again after a local scan." }),
        ],
      });
    }

    const overall = BADGES[panelState.status];
    const facts = [
      panelState.timestamp ? `Last scan ${panelState.timestamp}` : "Last scan: not recorded",
      panelState.age,
      panelState.scope,
      panelState.duration,
    ].filter(Boolean);

    const children = [
      Box({
        flexDirection: "row",
        gap: 1,
        children: [
          Text({ bold: true, children: "AgentShield" }),
          Text({
            color: overall.color,
            bold: true,
            children: `${overall.icon} ${overall.label.toUpperCase()}`,
          }),
        ],
      }),
      Text({ dimColor: true, children: facts.join(" · ") }),
    ];
    if (panelState.isStale) {
      children.push(Text({ color: "yellow", bold: true, children: "! This scan is older than 7 days." }));
    }
    for (const name of SCANNER_NAMES) {
      children.push(renderScanner(Box, Text, name, panelState.scanners.get(name)));
    }
    if (panelState.status === "findings") {
      children.push(Text({ color: "error", children: FINDINGS_NEXT_STEP }));
    }
    children.push(Text({ dimColor: true, children: "Read-only. It does not run scanners or change policy." }));

    return Box({ flexDirection: "column", gap: 0, children });
  });
}
