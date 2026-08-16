#!/bin/sh
set -eu
umask 077
test $# -eq 1 || { echo 'usage: install-tools.sh ABSOLUTE_DEST' >&2; exit 64; }
dest=$1
case $dest in /*) ;; *) echo 'destination must be absolute' >&2; exit 64;; esac
case ${TASK8_PYTHON_BIN-} in /*) ;; *) echo 'absolute TASK8_PYTHON_BIN required' >&2; exit 64;; esac
test "$($TASK8_PYTHON_BIN --version 2>&1)" = 'Python 3.12.13' || { echo 'Python 3.12.13 required' >&2; exit 70; }

# Reject every existing symlink component before creating the leaf.
probe=$dest
while test "$probe" != /; do
  test ! -L "$probe" || { echo 'symlink path component rejected' >&2; exit 70; }
  probe=${probe%/*}; test -n "$probe" || probe=/
done
parent=${dest%/*}; test -n "$parent" || parent=/
test -d "$parent" && test -O "$parent" || { echo 'unsafe destination parent' >&2; exit 70; }
if test -e "$dest"; then
  test -d "$dest" && test ! -L "$dest" && test -O "$dest" || { echo 'unsafe destination' >&2; exit 70; }
  test "$(/usr/bin/stat -c %a "$dest")" = 700 || { echo 'destination mode must be 0700' >&2; exit 70; }
  for entry in "$dest"/*; do
    test -e "$entry" || continue
    case ${entry##*/} in terraform|tflint) ;; *) echo 'unknown destination entry' >&2; exit 70;; esac
  done
else
  /usr/bin/mkdir -m 700 -- "$dest"
fi

tmp=$(/usr/bin/mktemp -d)
/usr/bin/chmod 700 "$tmp"
cleanup() { /usr/bin/find "$tmp" -type f -exec /usr/bin/shred -u -- {} \; 2>/dev/null || true; /usr/bin/rmdir "$tmp/extract" 2>/dev/null || true; /usr/bin/rmdir "$tmp" 2>/dev/null || true; }
trap cleanup EXIT HUP INT TERM

fetch() {
  url=$1; archive=$2; expected=$3
  /usr/bin/curl --fail --show-error --silent --location --proto '=https' --proto-redir '=https' --tlsv1.2 \
    --connect-timeout 10 --max-time 300 --noproxy '*' --proxy '' --output "$archive" "$url"
  size=$(/usr/bin/stat -c %s "$archive")
  test "$size" -le 268435456 || { echo 'archive exceeds bound' >&2; exit 70; }
  actual=$(/usr/bin/sha256sum "$archive"); actual=${actual%% *}
  test "$actual" = "$expected" || { echo 'archive checksum mismatch' >&2; exit 70; }
}

install_one() {
  archive=$1; binary=$2; members=$3; expected=$4
  listing=$(/usr/bin/unzip -Z1 "$archive")
  test "$listing" = "$members" || { echo 'archive member set mismatch' >&2; exit 70; }
  /usr/bin/mkdir -m 700 "$tmp/extract"
  /usr/bin/unzip -qq "$archive" "$binary" -d "$tmp/extract"
  source=$tmp/extract/$binary
  test -f "$source" && test ! -L "$source" && test "$('/usr/bin/stat' -c %h "$source")" = 1 || { echo 'unsafe extracted member' >&2; exit 70; }
  /usr/bin/chmod 755 "$source"
  /usr/bin/install -m 755 "$source" "$dest/$binary"
  /usr/bin/rm -f "$source"
  /usr/bin/rmdir "$tmp/extract"
  test "$($dest/$binary $expected 2>&1 | /usr/bin/head -n 1)" != ''
}

if test ! -e "$dest/terraform"; then
  fetch 'https://releases.hashicorp.com/terraform/1.15.5/terraform_1.15.5_linux_amd64.zip' "$tmp/terraform.zip" '702b2136af6728c8ff037f843dd2dbce2b7ad88786b7381d1d72aefa250f601c'
  install_one "$tmp/terraform.zip" terraform 'LICENSE.txt
terraform' version
fi
if test ! -e "$dest/tflint"; then
  fetch 'https://github.com/terraform-linters/tflint/releases/download/v0.64.0/tflint_linux_amd64.zip' "$tmp/tflint.zip" 'cca9d13e2e1d7a2c627af60ff899a3c9b74212899416aeb96ec764d2ef954537'
  install_one "$tmp/tflint.zip" tflint 'tflint' --version
fi
for binary in terraform tflint; do
  path=$dest/$binary
  test -f "$path" && test ! -L "$path" && test -O "$path" || { echo 'installed tool identity invalid' >&2; exit 70; }
  test "$(/usr/bin/stat -c %h "$path")" = 1 || { echo 'installed tool hardlink rejected' >&2; exit 70; }
  test "$(/usr/bin/stat -c %a "$path")" = 755 || { echo 'installed tool mode invalid' >&2; exit 70; }
  actual=$(/usr/bin/sha256sum "$path"); actual=${actual%% *}
  case $binary:$actual in
    terraform:d42b544fbd42bfab4f0ddfe1bd8ec985fbd59fb4fb7ff339d5f134c73e177279) ;;
    tflint:ebfaf169df4a7232dcf38063c5c302f7fd171fec5075fcbaec2a1ed8c5244592) ;;
    *) echo 'installed tool checksum invalid' >&2; exit 70;;
  esac
done
test "$($dest/terraform version | /usr/bin/head -n 1)" = 'Terraform v1.15.5'
test "$($dest/tflint --version | /usr/bin/head -n 1)" = 'TFLint version 0.64.0'
