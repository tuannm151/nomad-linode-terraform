#!/bin/sh
set -eu
umask 077

case ${1-} in static|provider) mode=$1;; *) echo 'usage: ci-gate.sh static|provider' >&2; exit 64;; esac
case ${TASK8_TOOL_DIR-} in /*) ;; *) echo 'BLOCKED: absolute TASK8_TOOL_DIR required' >&2; exit 70;; esac
case ${TASK8_PYTHON_BIN-} in /*) ;; *) echo 'BLOCKED: absolute TASK8_PYTHON_BIN required' >&2; exit 70;; esac
repo=$(CDPATH= cd -- "${0%/*}/.." && pwd -P)
"$TASK8_PYTHON_BIN" -I -B -c 'import pathlib,sys,os; r=pathlib.Path(sys.argv[1]).resolve(strict=True); sys.path.insert(0,str(r)); from scripts.infra_guard.common import reject_process_injection; reject_process_injection(os.environ)' "$repo"
test "$(/usr/bin/git -C "$repo" rev-parse --show-toplevel)" = "$repo"
terraform=$TASK8_TOOL_DIR/terraform
tflint=$TASK8_TOOL_DIR/tflint
test -f "$terraform" && test -x "$terraform" && test ! -L "$terraform"
test -f "$tflint" && test -x "$tflint" && test ! -L "$tflint"

task8_runpy() {
  module=$1; shift
  "$TASK8_PYTHON_BIN" -I -B -c 'import pathlib,runpy,sys; r=pathlib.Path(sys.argv.pop(1)); m=sys.argv.pop(1); r=r.resolve(strict=True); assert r.is_absolute() and m in {"scripts.infra_guard.cli","unittest"}; sys.path.insert(0,str(r)); sys.argv[0]=m; runpy.run_module(m,run_name="__main__",alter_sys=True)' "$repo" "$module" "$@"
}

test "$($TASK8_PYTHON_BIN --version 2>&1)" = 'Python 3.12.13'
test "$($terraform version | /usr/bin/head -n 1)" = 'Terraform v1.15.5'
test "$($tflint --version | /usr/bin/head -n 1)" = 'TFLint version 0.64.0'

runtime=$(/usr/bin/mktemp -d)
/usr/bin/chmod 700 "$runtime"
cleanup() { /usr/bin/find "$runtime" -type f -exec /usr/bin/shred -u -- {} \; 2>/dev/null || true; /usr/bin/find "$runtime" -depth -type d -exec /usr/bin/rmdir -- {} \; 2>/dev/null || true; }
trap cleanup EXIT HUP INT TERM
/usr/bin/mkdir -m 700 "$runtime/tfdata"
: > "$runtime/terraform.rc"
/usr/bin/chmod 600 "$runtime/terraform.rc"
task8_terraform() {
  /usr/bin/env TF_IN_AUTOMATION=1 TF_DATA_DIR="$runtime/tfdata" \
    TF_CLI_CONFIG_FILE="$runtime/terraform.rc" "$terraform" "$@"
}

if test "$mode" = static; then
  task8_terraform -chdir=infrastructure fmt -check -recursive -diff
  "$tflint" --chdir=infrastructure --recursive --config="$repo/.tflint.hcl" --format=compact
  task8_runpy scripts.infra_guard.cli policy --repo "$repo"
  task8_runpy unittest discover -s tests/repository -p 'test_*.py' -v
else
  schema="$runtime/schema.json"; transcript="$runtime/native.ndjson"
  task8_terraform -chdir=infrastructure init -backend=false -lockfile=readonly -input=false
  test "$(task8_terraform -chdir=infrastructure workspace show)" = default
  task8_terraform -chdir=infrastructure providers schema -json > "$schema"
  "$TASK8_PYTHON_BIN" -I -B -c 'import json,pathlib,sys; r=pathlib.Path(sys.argv[1]).resolve(strict=True); sys.path.insert(0,str(r)); from scripts.infra_guard.cli import validate_provider_schema; validate_provider_schema(json.loads(pathlib.Path(sys.argv[2]).read_bytes()))' "$repo" "$schema"
  task8_terraform -chdir=infrastructure validate -no-color
  task8_terraform -chdir=infrastructure test -json -verbose > "$transcript"
  "$TASK8_PYTHON_BIN" -I -B -c 'import pathlib,sys; r=pathlib.Path(sys.argv[1]).resolve(strict=True); sys.path.insert(0,str(r)); from scripts.infra_guard.cli import validate_native_transcript; counts=validate_native_transcript(pathlib.Path(sys.argv[2]).read_bytes()); print("NATIVE_OK total=66 suites="+",".join(f"{k}:{v}" for k,v in sorted(counts.items())))' "$repo" "$transcript"
  task8_runpy scripts.infra_guard.cli reviewed-shape-harness --repo "$repo"
fi
