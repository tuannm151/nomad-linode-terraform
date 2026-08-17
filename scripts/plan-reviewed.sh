#!/bin/sh
set -eu
umask 077
case ${1-} in bootstrap|outputs-only|dns-publish|edge-replace) intent=$1;; *) exit 64;; esac
test $# -eq 1
case ${TASK8_PYTHON_BIN-} in /*) ;; *) echo 'BLOCKED: absolute TASK8_PYTHON_BIN required' >&2; exit 70;; esac
case $0 in /*) script=$0;; *) script=$PWD/$0;; esac
repo=$(CDPATH= cd -- "${script%/*}/.." && pwd -P)
"$TASK8_PYTHON_BIN" -I -B -c 'import pathlib,sys,os; r=pathlib.Path(sys.argv[1]).resolve(strict=True); sys.path.insert(0,str(r)); from scripts.infra_guard.common import reject_process_injection; reject_process_injection(os.environ)' "$repo"
git_repo=$(/usr/bin/git -C "$repo" rev-parse --show-toplevel)
test "$git_repo" = "$repo"
runpy='import pathlib,runpy,sys; r=pathlib.Path(sys.argv.pop(1)); m=sys.argv.pop(1); r=r.resolve(strict=True); assert r.is_absolute() and m in {"scripts.infra_guard.cli","unittest"}; sys.path.insert(0,str(r)); sys.argv[0]=m; runpy.run_module(m,run_name="__main__",alter_sys=True)'
"$TASK8_PYTHON_BIN" -I -B -c "$runpy" "$repo" scripts.infra_guard.cli pre-plan --intent "$intent"
"$TASK8_PYTHON_BIN" -I -B -c "$runpy" "$repo" scripts.infra_guard.cli post-plan --intent "$intent"
