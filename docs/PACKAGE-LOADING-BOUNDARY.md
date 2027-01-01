# Package loading boundary

The public loader accepts a **JSON envelope** with a manifest and base64-encoded file map. It does not accept ZIP archives and does not extract archive streams. `adm-zip` is not a runtime dependency.

Security checks applied to JSON envelopes:

- Ed25519 publisher signature and SHA-256 digest verification.
- Exact equality between declared and supplied file lists.
- Relative-path validation; absolute paths, traversal, backslashes, encoded separators and duplicate paths are rejected.
- Limits: 512 files, 20 MiB per decoded file, 100 MiB total decoded content.
- Staged writes with exclusive file creation and registry-root containment checks.
- Imported executable plugin content remains quarantined; capability and creative-asset content is data only and is never auto-executed.

ZIP support, if introduced later, must be a separate explicitly versioned transport with archive-entry path traversal, symlink, compression-ratio, file-count and expanded-size tests. Do not silently route ZIP bytes into the current JSON-envelope loader.
