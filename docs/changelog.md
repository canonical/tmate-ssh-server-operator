# Changelog

This changelog documents user-relevant changes to the tmate SSH server charm.

## 2026-12-15

### Added

- Add the `haproxy-route-tcp` integration to expose the tmate SSH server through the HAProxy charm. The HAProxy endpoint is advertised in tmate session connection strings, the `debug-ssh` integration data and the `get-server-config` action output. The integration supports only a single tmate SSH server unit: if the application has more than one unit, the charm sets a blocked status. Remove the extra units before integrating the application with HAProxy.
- Add the `port` configuration to set the port the tmate SSH server listens on, and the `advertised-host` configuration to override the host advertised to tmate clients, for example when the server is reached through NAT.

## 2026-10-14

### Added

- Add a CC008-compliant Terraform module under `terraform/charm` to deploy the charm, with CI workflows for testing, compliance checking, release tagging and documentation generation.

## 2026-10-12

### Added

- Emit OWASP-structured security event logs (`sys_startup`, `sys_restart`, and `authz_admin` for the `get-server-config` action). See [Security logs](reference/security-logs.md).
- Add vendor-neutral Sigma detection rules for the charm security events under `docs/security/sigma/tmate-ssh-server/`, with a `tox -e sigma-lint` validation environment.

## 2026-10-07

### Fixed

- Remove tmate server containers that the charm did not start before restarting the workload, so they cannot keep the SSH port and block an upgrade.

## 2026-10-05

### Fixed

- Refresh the tmate server image and require patched `setuptools` and `wheel` in the charm.
- Restart the workload on charm upgrade when its service changes, so existing units receive the refreshed image.

## 2025-12-17

- Moved charm-architecture.md from Explanation to Reference category.

## 2025-10-28

- Added docs on how to upgrade the charm.

## 2025-10-14

- Fixed the charm status not reflecting errors with starting the tmate SSH daemon.

## 2025-08-20

- Added changelog to track user relevant changes.
