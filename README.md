# Reviewed Phase 1 Linode infrastructure

This repository’s Terraform boundary provisions only the reviewed Linode network, three-server quorum, bounded client pools, firewalls, placement groups, encrypted server volumes, NodeBalancer edge, and optional proxied Cloudflare DNS records. It does not install or configure Nomad, Consul, Vault, Ansible, TLS, or workloads.

## Trusted gate entry

Run gates from a trusted Linux controller using an empty environment and the pinned tools installed by `scripts/install-tools.sh`. Interactive invocation from an already-injected shell is unsupported.

```sh
/usr/bin/env -i HOME="$private_home" PATH=/usr/bin:/bin LC_ALL=C LANG=C TZ=UTC \
  TASK8_TOOL_DIR="$tool_dir" TASK8_PYTHON_BIN="$python_bin" \
  /usr/bin/make infrastructure-static
```

The isolated Python launcher uses `-I -B -c` with the repository inserted explicitly; it never relies on `PYTHONPATH` or user site packages.

## Public commands

- `make infrastructure-static` runs format, bundled-language TFLint, active-HCL policy, and repository tests without credentials.
- `make infrastructure-ci` runs provider schema/validation, the single authoritative 66-run native transcript, and the hermetic reviewed-shape harness.
- `make infrastructure-plan INTENT=bootstrap|outputs-only|dns-publish|edge-replace` creates a reviewed saved plan and immutable seal.
- `make infrastructure-apply INTENT=...` revalidates a separate human approval and applies only that reviewed saved plan.
- `make infrastructure-verify-publication` performs bounded record, DNS, HTTPS, Cloudflare, Linode, and signed-origin checks without mutation.

Operational invocations require a clean detached worktree at the independently reviewed runtime commit, a mode-0700 environment directory directly under `infrastructure/environments/`, exact `backend.hcl` identity, and private tfvars. The doctor never accepts arbitrary Terraform arguments, a plan outside `.artifacts/`, `-auto-approve`, destroy, or an implicit variable file.

Credential roles are separated. Terraform mutation receives the Linode/backend credentials and the Cloudflare writer only for `dns-publish`; state-conditioned read-only plans may map the separate Cloudflare reader; an outputs-only saved-plan apply receives no Cloudflare credential. API checks receive no backend or writer credential. Every Terraform role has only the controlled `TF_IN_AUTOMATION`, fresh `TF_DATA_DIR`, and fresh `TF_CLI_CONFIG_FILE` variables.

Strict placement remains an apply-time capacity guard: never silently relax it or reduce the three-server quorum. The only supported edge replacement is the internally fixed `-replace=module.edge["production"].linode_nodebalancer.ingress`, after DNS withdrawal and explicit downtime approval.

DNS publication is blocked until Phase 3 supplies a separately reviewed policy and fresh detached SSHSIG evidence from one pinned system allocation on every current general client. Each probe uses Proxy Protocol v2 at that allocation’s own bound ingress through the enrolled SSH management path. Controller-origin, local-socket, server, or public-NodeBalancer substitutes are invalid.

Successful publication records immutable manifest/policy snapshots, a controller receipt, and a bounded active receipt-chain manifest. Renewals never apply Terraform. Checkpoint at active depth 24 before the hard cap of 32; finalization may only index an authenticated committed orphan and cannot manufacture an apply receipt. A later commit cannot replace the commit bound into a plan, approval, or receipt chain.
