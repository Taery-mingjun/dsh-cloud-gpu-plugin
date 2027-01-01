#!/usr/bin/env node
/**
 * Public distribution repositories must not fetch or embed a private source checkout.
 * Synchronization is performed in the authorized development workspace; this repository
 * only verifies and packages a reviewed, committed snapshot.
 */
process.stderr.write(JSON.stringify({
  ok: false,
  code: 'PUBLIC_SOURCE_SYNC_DISABLED',
  message: 'Source synchronization is disabled in the public plugin repository.',
  remediation: 'Prepare a reviewed snapshot in the authorized development workspace, then commit the snapshot and its SHA-256 manifest here.'
}) + '\n')
process.exitCode = 2
