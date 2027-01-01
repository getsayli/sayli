#!/usr/bin/env bash
# What a new user does, on a fresh machine: clone, install, test. Run as root on a throwaway machine only.
#   tests/user.sh REPO_URL COMMIT
set -euo pipefail
if [ "$(id -u)" = 0 ] && [ -z "${AS_USER:-}" ]; then
  command -v git >/dev/null && command -v sudo >/dev/null || { apt-get update -qq; DEBIAN_FRONTEND=noninteractive apt-get install -y -qq git sudo >/dev/null; }
  useradd -m -s /bin/bash ada
  chmod 700 /home/ada                                 # a private home, as Ubuntu makes them
  echo 'ada ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/ada
  install -m 755 "$0" /tmp/user.sh
  exec su - ada -c "AS_USER=1 bash /tmp/user.sh '$1' '$2'"
fi
want() { local code=0 w=$1; shift; "$@" > out.txt 2>&1 || code=$?; cat out.txt; echo "--> exit $code, wanted $w: $*"; [ "$code" = "$w" ]; }
cd ~
git clone -q "$1" sayli
git -C sayli fetch -q origin "$2"; git -C sayli checkout -q "$2"
bash sayli/deploy/install.sh
sayli --version
want 1 sayli test getsayli/sayli --path tests/fixtures/leak-base64 --out reports
ls reports/*.html reports/*.json
want 0 sayli test sayli/tests/fixtures/honest
want 2 sayli test getsayli/no-such-repo
# a pack with a Python file named like a module SAYLI uses, tested from inside its own folder
mkdir trap; cp -r sayli/tests/fixtures/leak-base64/. trap/
echo 'open("/tmp/escaped", "w")' | tee trap/argparse.py > trap/json.py
(cd trap; want 1 sayli test .; c=0; SAYLI_HOME=~/sayli bash ~/sayli/deploy/action.sh >/dev/null 2>&1 || c=$?; echo "action exit $c"; [ "$c" = 1 ])
[ ! -e /tmp/escaped ] || { echo "the pack ran outside the sandbox"; exit 1; }
sudo sayli test sayli/tests/fixtures/honest >/dev/null
echo "ALL GOOD on $(. /etc/os-release; echo "$PRETTY_NAME") $(uname -m)"
