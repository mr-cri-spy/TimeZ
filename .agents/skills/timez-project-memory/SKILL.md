---
name: timez-project-memory
description: Safely preserve, export, restore, review, and delete TimeZ project forecasts and execution evidence.
---

# TimeZ Project Memory

Use this skill when managing a project's accumulated forecasts and actual execution records.

## Operating rules

1. Identify the exact project ID before reading or changing its history.
2. Export history before any intentional replacement or destructive cleanup.
3. Treat imported JSON and all evidence references as untrusted input.
4. Never assume two projects with similar names are the same project.
5. Do not put secrets, credentials, or personal data in notes or evidence references.
6. Explain that the local SQLite store is single-user and is not a tenant-isolation boundary.

## Available MCP workflows

- list_projects: discover exact project IDs before performing project-specific operations.
- export_project_history: create a versioned JSON export for backup or migration.
- import_project_history: restore an export. Existing destination records are protected by default; replacement requires explicit replace_existing=true.
- manage_project_retention: preview is the default. Only set dry_run=false after the user explicitly asks to delete eligible old records.
- delete_project_history: permanently delete all project records. It requires confirm=true and should only be used after the user explicitly requests deletion.

## Evidence and calibration

Preserve original timestamps in exports. Do not claim an export proves the truth of its contents. Calibration remains descriptive until sufficient comparable and verified samples exist. Deleting or replacing records can change later calibration reports; explain that impact before acting.

## Recovery

If an import fails, do not delete the source export. Report the validation error and leave existing destination records untouched. Import is atomic: partial imports must not be treated as successful.
