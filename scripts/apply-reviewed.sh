#!/bin/sh
set -eu
umask 077
case ${TASK8_PYTHON_BIN-} in /*) ;; *) echo 'BLOCKED: absolute TASK8_PYTHON_BIN required' >&2; exit 70;; esac
repo=$(CDPATH= cd -- "${0%/*}/.." && pwd -P)
"$TASK8_PYTHON_BIN" -I -B -c 'import pathlib,sys,os; r=pathlib.Path(sys.argv[1]).resolve(strict=True); sys.path.insert(0,str(r)); from scripts.infra_guard.common import reject_process_injection; reject_process_injection(os.environ)' "$repo"
test "$(/usr/bin/git -C "$repo" rev-parse --show-toplevel)" = "$repo"
runpy='import pathlib,runpy,sys; r=pathlib.Path(sys.argv.pop(1)); m=sys.argv.pop(1); r=r.resolve(strict=True); assert r.is_absolute() and m in {"scripts.infra_guard.cli","unittest"}; sys.path.insert(0,str(r)); sys.argv[0]=m; runpy.run_module(m,run_name="__main__",alter_sys=True)'
if test "${1-}" = verify-publication; then
  test $# -eq 1
  exec "$TASK8_PYTHON_BIN" -I -B -c "$runpy" "$repo" scripts.infra_guard.cli verify-publication
fi
case ${1-} in bootstrap|outputs-only|dns-publish|edge-replace) intent=$1;; *) exit 64;; esac
test $# -eq 1
case ${TASK8_APPROVAL_FILE-} in /*) ;; *) echo 'BLOCKED: absolute TASK8_APPROVAL_FILE required' >&2; exit 70;; esac
case ${TASK8_TOOL_DIR-}:${TASK8_PLAN_FILE-} in /*:/*) ;; *) echo 'BLOCKED: absolute tool and plan paths required' >&2; exit 70;; esac
runtime=$(/usr/bin/mktemp -d); /usr/bin/chmod 700 "$runtime"
trap '/usr/bin/find "$runtime" -type f -exec /usr/bin/shred -u -- {} \; 2>/dev/null || true; /usr/bin/find "$runtime" -depth -type d -exec /usr/bin/rmdir -- {} \; 2>/dev/null || true' EXIT HUP INT TERM
/usr/bin/mkdir -m 700 "$runtime/home" "$runtime/config" "$runtime/cache" "$runtime/data" "$runtime/tmp" "$runtime/tfdata"
: > "$runtime/terraform.rc"; /usr/bin/chmod 600 "$runtime/terraform.rc"
tf_base() {
  /usr/bin/env -i HOME="$runtime/home" XDG_CONFIG_HOME="$runtime/config" XDG_CACHE_HOME="$runtime/cache" XDG_DATA_HOME="$runtime/data" TMPDIR="$runtime/tmp" PATH=/usr/bin:/bin LC_ALL=C LANG=C TZ=UTC TF_IN_AUTOMATION=1 TF_DATA_DIR="$runtime/tfdata" TF_CLI_CONFIG_FILE="$runtime/terraform.rc" LINODE_TOKEN="$LINODE_TOKEN" AWS_ACCESS_KEY_ID="$AWS_ACCESS_KEY_ID" AWS_SECRET_ACCESS_KEY="$AWS_SECRET_ACCESS_KEY" ${AWS_SESSION_TOKEN+AWS_SESSION_TOKEN="$AWS_SESSION_TOKEN"} "$@"
}
tf_mutation() {
  if test "$intent" = dns-publish; then
    /usr/bin/env -i HOME="$runtime/home" XDG_CONFIG_HOME="$runtime/config" XDG_CACHE_HOME="$runtime/cache" XDG_DATA_HOME="$runtime/data" TMPDIR="$runtime/tmp" PATH=/usr/bin:/bin LC_ALL=C LANG=C TZ=UTC TF_IN_AUTOMATION=1 TF_DATA_DIR="$runtime/tfdata" TF_CLI_CONFIG_FILE="$runtime/terraform.rc" LINODE_TOKEN="$LINODE_TOKEN" CLOUDFLARE_API_TOKEN="$CLOUDFLARE_API_TOKEN" AWS_ACCESS_KEY_ID="$AWS_ACCESS_KEY_ID" AWS_SECRET_ACCESS_KEY="$AWS_SECRET_ACCESS_KEY" ${AWS_SESSION_TOKEN+AWS_SESSION_TOKEN="$AWS_SESSION_TOKEN"} "$@"
  else
    tf_base "$@"
  fi
}
tf_mutation "$TASK8_TOOL_DIR/terraform" -chdir=infrastructure init -backend-config="$TASK8_BACKEND_HCL" -lockfile=readonly -input=false >/dev/null
result=$("$TASK8_PYTHON_BIN" -I -B -c "$runpy" "$repo" scripts.infra_guard.cli pre-apply --intent "$intent" --approval "$TASK8_APPROVAL_FILE")
case $result in ALREADY_CURRENT) exit 0;; MUTATING) ;; *) echo 'BLOCKED: invalid pre-apply result' >&2; exit 70;; esac
if ! tf_mutation "$TASK8_TOOL_DIR/terraform" -chdir=infrastructure apply -input=false -lock=true -lock-timeout=5m "$TASK8_PLAN_FILE"; then
  echo 'BLOCKED: Terraform apply failed; automatic retry forbidden' >&2
  exit 1
fi
if ! "$TASK8_PYTHON_BIN" -I -B -c "$runpy" "$repo" scripts.infra_guard.cli post-apply --intent "$intent"; then
  echo 'APPLIED; RECEIPT_BLOCKED' >&2
  exit 1
fi
