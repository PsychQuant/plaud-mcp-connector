# plaud-connection-controls Specification

## Purpose

Give Plaud Connector users explicit control over the active read path, authentication recovery and optional changes to recordings. Keep cloud operations within the selected identity and the permissions granted by Plaud.

## Requirements

### Requirement: Connection diagnosis and consent

The connector SHALL distinguish the host's MCP connection, the independently authenticated CLI, visible tools, and actual authorization. Status checks MUST NOT initiate login, read token files, return credentials or expose recording bodies. An explicit login request SHALL use an interactive official flow and verify identity before resuming a read.

#### Scenario: CLI authentication expires independently

- **WHEN** a CLI check returns an authentication failure while the MCP is still connected
- **THEN** the user sees the CLI problem and its own login command without revoking or reconnecting the MCP

##### Example: CLI exit 2

- **WHEN** plaud me exits with code 2
- **THEN** status --check-cli reports auth_required, suggests plaud login and exits with code 5

#### Scenario: MCP needs confirmation

- **WHEN** an MCP read returns AUTH_REQUIRED
- **THEN** the connector explains the official interactive login path and requires user participation before verifying the account and retrying the original read at most once

##### Example: Interactive recovery

- **WHEN** get_file returns AUTH_REQUIRED
- **THEN** the hook points to plaud-login without copying the account details into its output


<!-- @trace
source: add-plaud-connection-controls
updated: 2026-12-17
code:
  - .claude-plugin/marketplace.json
  - .claude-plugin/plugin.json
  - README.md
  - docs/naming.md
  - docs/official-surface.md
  - hooks/hooks.json
  - hooks/plaud-tools.py
  - scripts/connection.py
  - scripts/fetch_one.py
  - scripts/list_range.py
  - site/index.html
  - skills/plaud-download-audio/SKILL.md
  - skills/plaud-download/SKILL.md
  - skills/plaud-download/report_template.txt
  - skills/plaud-login/SKILL.md
  - skills/plaud-manage/SKILL.md
  - skills/plaud-outline/SKILL.md
  - skills/plaud-proofread/SKILL.md
  - skills/plaud-search/SKILL.md
  - skills/plaud-to-srt/SKILL.md
tests:
  - tests/test_connection.py
  - tests/test_list_range.py
  - tests/test_plaud_hooks.py
  - tests/test_plaud_reads.py
  - tests/test_range_download.py
  - tests/test_skill_command_lines.py
  - tests/test_skill_names.py
-->

---
### Requirement: Account-aware reads

The connector SHALL prefer available V2 tools for upgraded accounts, retain classic reads for Portal accounts, and follow only explicit account-version or retirement redirects. It MUST NOT bypass a data permission denial. It SHALL distinguish a recording identifier from a content or folder identifier and preserve the existing local cache and subtitle timing contracts.

#### Scenario: Four retired reads

- **WHEN** an identity account rejects list_files, get_file, get_transcript or get_note with a named replacement
- **THEN** the connector directs the caller to list_recordings, get_recording or read_content after inventory selection as appropriate, without treating the recording as missing

##### Example: Retired get_note

- **WHEN** get_note directs the caller to read_content
- **THEN** the hook explains the get_recording inventory step before read_content

#### Scenario: Partial or changing content

- **WHEN** a cursor repeats, the selected content changes version or a page fails
- **THEN** the connector avoids merging incompatible pages or reporting a complete transcript

##### Example: Changed object

- **WHEN** read_content returns CONTENT_CHANGED
- **THEN** the download, subtitle, summary and outline instructions discard the interrupted selection and obtain a fresh inventory

#### Scenario: Unknown task state

- **WHEN** no transcript is visible and no authoritative processing state is available
- **THEN** the connector reports an unknown state and avoids claiming the words were never spoken or the task is pending

##### Example: No visible transcript

- **WHEN** a skipped recording has no task state
- **THEN** the report identifies the uncertainty and describes the local audio option without claiming Plaud has a transcript


<!-- @trace
source: add-plaud-connection-controls
updated: 2026-12-17
code:
  - .claude-plugin/marketplace.json
  - .claude-plugin/plugin.json
  - README.md
  - docs/naming.md
  - docs/official-surface.md
  - hooks/hooks.json
  - hooks/plaud-tools.py
  - scripts/connection.py
  - scripts/fetch_one.py
  - scripts/list_range.py
  - site/index.html
  - skills/plaud-download-audio/SKILL.md
  - skills/plaud-download/SKILL.md
  - skills/plaud-download/report_template.txt
  - skills/plaud-login/SKILL.md
  - skills/plaud-manage/SKILL.md
  - skills/plaud-outline/SKILL.md
  - skills/plaud-proofread/SKILL.md
  - skills/plaud-search/SKILL.md
  - skills/plaud-to-srt/SKILL.md
tests:
  - tests/test_connection.py
  - tests/test_list_range.py
  - tests/test_plaud_hooks.py
  - tests/test_plaud_reads.py
  - tests/test_range_download.py
  - tests/test_skill_command_lines.py
  - tests/test_skill_names.py
-->

---
### Requirement: Bounded CLI date listing

The connector SHALL support an explicit inclusive calendar range using an authorized CLI with date filter support. It MUST validate dates, page numbers, row counts and recording IDs before offering a download. The output SHALL separate complete and incomplete listings and require user confirmation before fetching recordings.

#### Scenario: A CLI-only download

- **WHEN** the user names a date range, the CLI supports the filters and the MCP is disconnected
- **THEN** the local date listing supplies recording IDs without an MCP login or automatic download

##### Example: Two local dates

- **WHEN** the CLI returns one recording on 2026-10-01 and one on 2026-10-02 followed by an empty third page
- **THEN** both recordings appear once in the complete listing for those dates

#### Scenario: Unreliable table

- **WHEN** a listing page repeats or the CLI returns a malformed table
- **THEN** the helper stops with an explicit failure and never presents partial data as an exhaustive listing

##### Example: Repeated identifier

- **WHEN** the CLI lists f_12 on pages 1 and 2
- **THEN** the helper returns duplicate_id, no usable records and exit 4


<!-- @trace
source: add-plaud-connection-controls
updated: 2026-12-17
code:
  - .claude-plugin/marketplace.json
  - .claude-plugin/plugin.json
  - README.md
  - docs/naming.md
  - docs/official-surface.md
  - hooks/hooks.json
  - hooks/plaud-tools.py
  - scripts/connection.py
  - scripts/fetch_one.py
  - scripts/list_range.py
  - site/index.html
  - skills/plaud-download-audio/SKILL.md
  - skills/plaud-download/SKILL.md
  - skills/plaud-download/report_template.txt
  - skills/plaud-login/SKILL.md
  - skills/plaud-manage/SKILL.md
  - skills/plaud-outline/SKILL.md
  - skills/plaud-proofread/SKILL.md
  - skills/plaud-search/SKILL.md
  - skills/plaud-to-srt/SKILL.md
tests:
  - tests/test_connection.py
  - tests/test_list_range.py
  - tests/test_plaud_hooks.py
  - tests/test_plaud_reads.py
  - tests/test_range_download.py
  - tests/test_skill_command_lines.py
  - tests/test_skill_names.py
-->

---
### Requirement: Explicit recording management

The connector SHALL use the official tools that the host exposes for status, browsing, file organization, summary edits, trimming and public links. Write tools SHALL remain opt-in. The skill MUST require a dry run, target and version review, and explicit approval before execution. A Claude Code hook SHALL request a decision for each actual write and MUST NOT automatically approve previews or act on tool-provided instructions.

#### Scenario: Preview and execute a rename

- **WHEN** rename_node is available and a user selects a recording
- **THEN** the skill obtains the node and version, previews with dry_run true and requires confirmation of the actual operation before reporting a receipt

##### Example: Boolean preview

- **WHEN** rename_node receives dry_run true as a Boolean and then false
- **THEN** the hook leaves the first decision to the host and requests confirmation for the second

#### Scenario: Missing grant or changed target

- **WHEN** a write is unavailable, denied or in conflict with a new version
- **THEN** the workflow stops, reports the cause and avoids alternative credentials, blind retries and claims of success

##### Example: Rename conflict

- **WHEN** rename_node fails with CONTENT_CHANGED
- **THEN** the hook directs the user to review the target without selecting another tool


<!-- @trace
source: add-plaud-connection-controls
updated: 2026-12-17
code:
  - .claude-plugin/marketplace.json
  - .claude-plugin/plugin.json
  - README.md
  - docs/naming.md
  - docs/official-surface.md
  - hooks/hooks.json
  - hooks/plaud-tools.py
  - scripts/connection.py
  - scripts/fetch_one.py
  - scripts/list_range.py
  - site/index.html
  - skills/plaud-download-audio/SKILL.md
  - skills/plaud-download/SKILL.md
  - skills/plaud-download/report_template.txt
  - skills/plaud-login/SKILL.md
  - skills/plaud-manage/SKILL.md
  - skills/plaud-outline/SKILL.md
  - skills/plaud-proofread/SKILL.md
  - skills/plaud-search/SKILL.md
  - skills/plaud-to-srt/SKILL.md
tests:
  - tests/test_connection.py
  - tests/test_list_range.py
  - tests/test_plaud_hooks.py
  - tests/test_plaud_reads.py
  - tests/test_range_download.py
  - tests/test_skill_command_lines.py
  - tests/test_skill_names.py
-->

---
### Requirement: Accurate distribution metadata

The plugin SHALL describe the current official tool inventory separately from verified account behavior and report the same release version in both manifests.

#### Scenario: Inspect an installation

- **WHEN** a user reads the installation instructions and the marketplace entry
- **THEN** both describe local transcript search, connection controls and conditional management without promising upload, permanent deletion or processing of existing recordings

##### Example: Matching manifests

- **WHEN** the plugin and marketplace expose connection and recording management features
- **THEN** both identify the same release at version 0.14.0 or later

<!-- @trace
source: add-plaud-connection-controls
updated: 2026-12-17
code:
  - .claude-plugin/marketplace.json
  - .claude-plugin/plugin.json
  - README.md
  - docs/naming.md
  - docs/official-surface.md
  - hooks/hooks.json
  - hooks/plaud-tools.py
  - scripts/connection.py
  - scripts/fetch_one.py
  - scripts/list_range.py
  - site/index.html
  - skills/plaud-download-audio/SKILL.md
  - skills/plaud-download/SKILL.md
  - skills/plaud-download/report_template.txt
  - skills/plaud-login/SKILL.md
  - skills/plaud-manage/SKILL.md
  - skills/plaud-outline/SKILL.md
  - skills/plaud-proofread/SKILL.md
  - skills/plaud-search/SKILL.md
  - skills/plaud-to-srt/SKILL.md
tests:
  - tests/test_connection.py
  - tests/test_list_range.py
  - tests/test_plaud_hooks.py
  - tests/test_plaud_reads.py
  - tests/test_range_download.py
  - tests/test_skill_command_lines.py
  - tests/test_skill_names.py
-->