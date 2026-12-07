# Rollback of known AgentShield payloads

This design covers an existing file that AgentShield previously installed and
later overwrites. It does not authorize a backup of the user profile or of an
unknown configuration file. The first receipt implementation covers only the
Windows Claude managed status line, in the opt-in source-checkout pilot.

## Admission

An existing file is eligible only when all of these conditions hold:

1. A manifest names the destination as an `overwrite` target. A documented
   prior AgentShield payload exists for that target and OS.
2. The file is a regular file. It has no reparse point and no symbolic-link
   parent escape. Its bytes match the SHA-256 of the prior payload.
3. The prior payload is in the same reviewed source checkout. The receipt
   code pins its digest and checks it before installation and before
   restoration. The receipt stores the payload identifier and the hashes,
   never the previous file contents.
4. A private receipt directory for the run exists before installation. The
   installer writes a provisional marker before it changes the target.

Any unknown or customized file keeps a `manual_review` receipt. A `.bak` file
created by the current installer is not a trusted rollback source: it has no
private storage or retention contract.

## Receipt and restoration

The completed receipt records the absolute destination, the previous payload
ID and SHA-256, the installed SHA-256, the file identity and timestamps, and
the selected target. The installer clears the provisional marker only after
the completed receipt is durable. An interrupted operation leaves the marker
for operator review.

```mermaid
flowchart LR
    a["Check admission<br/>known prior payload, SHA-256 match"] --> b["Write provisional marker"]
    b --> c["Overwrite the target"]
    c --> d["Write completed receipt"]
    d --> e["Clear the marker"]
    c -. "crash or receipt failure" .-> f["Marker stays<br/>batch rollback blocked"]
    e --> g["Rollback preview<br/>read-only"]
    g --> h["Rollback apply<br/>re-check, locked write, restore bytes"]
    h -. "destination changed" .-> i["Refuse: no overwrite"]
```

Restoring an older managed script can lower the security posture. Applying a
receipt to the real Windows managed status-line path requires an elevated
operator action; preview remains read-only.

Preview verifies the receipt, the prior packaged payload, the current
destination identity, and the installed hash. Apply does those checks again
immediately before a locked write. Then it restores the previous bytes. If a
write or the metadata restoration fails, it reports a partial failure. If the
destination changed, rollback does not overwrite it. If a receipt in the run
is blocked or preview-only, batch apply stays blocked.

The first implementation is the Claude managed status-line script. On the
pilot Windows endpoint, its installed bytes matched the first public
AgentShield revision. A temporary replacement with the current payload made
all five managed detector checks pass. The canary restored the original file; it did
not exercise receipt rollback. The isolated Windows test now covers preview,
restore, changed-file refusal, invalid prior digest, and the existing
Administrator gate. It also injects a receipt-writing failure after the
managed file changes and confirms that the provisional marker blocks batch
rollback. A separate fixture kills only the installer child process at that
same point; the surviving marker again blocks batch rollback.

## Files without a known prior payload

A reviewed AgentShield payload cannot recreate some managed JSON files,
merged settings, hooks, and user-supplied files. They stay manual-review
items. A byte-for-byte backup needs a separate storage and retention design
that an administrator manages. That design must include encryption, access
control, bounded file selection, a deletion policy, and recovery after a
partial restore. This pilot does not back up unknown file content.
