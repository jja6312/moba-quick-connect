# Moba Quick Connect

<!-- impeccable:product-schema 1 -->

## Platform

Windows desktop application, built with Python and PySide6 (Qt). MobaXterm is installed separately.

## Users

Windows users entering and maintaining SSH/RDP connection definitions for MobaXterm, including connections shared with FoldTerm through a `.mobaquick.zip` file.

## Product Purpose

Open a compact connection editor from the tray or `Ctrl+Shift+Space`, enter one or many connections in the same table, and explicitly apply them to MobaXterm. Saved defaults reduce repeated entry. Registration and requests to open a session do not establish successful server authentication.

## Operating Context

**Operate mode:** this is a working utility. Keep connection entry, shared-file status, row actions and MobaXterm actions easy to reach. Preserve the incumbent compact table, keyboard navigation, collapsible Bastion fields, preset themes and custom accent selection when extending it.

Shared connections and this PC's settings have separate storage. Drafts, local key paths, defaults, themes and executable paths require preservation. Shared-file saving and MobaXterm reflection remain separate workflows; cloud synchronization and remote login are external operations.

## Capabilities and Constraints

- The header **업데이트** button and file/tray **새 버전 확인** entries open the update dialog and request the latest public stable release. Starting the app alone does not check, download or install updates.
- Show the current version, a newer version and plain-text release notes before offering **새 버전 다운로드**. Equal/older versions, drafts and prereleases are not offered for download. Release requests do not send connections, keys, settings or login credentials.
- Download `Install.cmd` and its versioned payload together into a unique `MobaQuickConnect-v…` directory inside Windows Downloads. Show byte/percentage progress and verify both files' sizes and SHA-256 values against public GitHub release metadata.
- **취소** requests cancellation and cleanup of this attempt's temporary files. Failures show an explanation and **다시 확인** so the user can check and download again. Existing download folders are preserved.
- After successful download, show the saved location and separate choices: **다운로드 폴더 열기**, **설치하고 다시 열기**, or **닫기**. Download completion does not start installation. A folder-open request can fail; keep the location and manual `Install.cmd` route available.
- Installation first preserves current connection input on this PC, including input created before choosing a shared file. Abort if preservation fails or MobaXterm reflection is in progress. The separate installer waits for this app to exit normally, verifies the downloaded files again, then installs and reopens it. Updating does not close MobaXterm or reflect connections.

- Row activation checkboxes and the all-active/all-inactive controls save device-local desired choices only. They do not close/restart MobaXterm or open a session. **MobaXterm 반영** applies these choices together; only successfully reactivated sessions request opening afterward. Pending choices survive cancellation, failure and app restart.

## Product Principles

- Require explicit choices for checking, downloading and installing an update.
- Preserve connection work and existing files across errors, cancellation and restart.
- Extend the existing utility workflow and theme system without replacing its visual identity.
- Describe a requested action separately from verified installation, folder visibility, synchronization or authentication success.

## Evidence on Hand

Product behavior is documented in `README.md` and implemented in `app.py`, `update_dialog.py`, `updates.py` and `themes.py`. The incumbent table reference is `work/windows-final-1113/qa/duplicate-registration/03-replace-completed.png`. The eight screenshots and `verification.json` under `work/windows-final-1120/qa/updates/` cover the entry, minimum window, new/current release, progress, completion, light theme and retry states. Their release/download data are synthetic; they do not establish installation, Explorer visibility, PC synchronization or server authentication on the user's PC.
