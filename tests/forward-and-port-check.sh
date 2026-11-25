#!/usr/bin/env bash
# Tests for `sandbox forward` and the host-side part of the sandbox check (no
# published ports). podman and devcontainer are fakes first on PATH; socat is
# real. Runs anywhere, also inside the sandbox: bash tests/forward-and-port-check.sh
set -uo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"
pids=()
cleanup() {
    [ ${#pids[@]} -eq 0 ] || kill "${pids[@]}" 2>/dev/null
    wait 2>/dev/null
    rm -rf "$tmp"
}
trap cleanup EXIT
failures=0
command -v socat >/dev/null || { echo "socat is needed for these tests."; exit 1; }
command -v ss >/dev/null || { echo "ss (iproute2) is needed for these tests."; exit 1; }

# SANDBOX_TEST skips the sandbox command's "not inside a container" guard.
export SANDBOX_TEST=1

# The fake podman and docker know one container, FAKE_ID (unset: not running). `exec`
# runs the command locally, as if in the container; FAKE_GONE=1 makes it fail
# like podman does for a container that was removed.
mkdir "$tmp/bin"
cat > "$tmp/bin/podman" <<'EOF'
#!/usr/bin/env bash
[ -z "${FAKE_ENGINE_LOG:-}" ] || printf 'podman %s\n' "$*" >> "$FAKE_ENGINE_LOG"
case "$1" in
    ps) [ -z "${FAKE_ID:-}" ] || echo "$FAKE_ID" ;;
    port) [ -z "${FAKE_PORTS:-}" ] || printf '%s\n' "$FAKE_PORTS" ;;
    exec)
        [ "$2" = -i ] && [ "$3" = "$FAKE_ID" ] || { echo "fake podman: unexpected $*" >&2; exit 125; }
        if [ "${FAKE_GONE:-}" = 1 ]; then
            echo "Error: no container with name or ID \"$3\" found: no such container" >&2
            exit 125
        fi
        shift 3
        exec "$@"
        ;;
    rm)
        [ -n "${FAKE_RM_LOG:-}" ] && printf '%s\n' "$*" >> "$FAKE_RM_LOG"
        ;;
    *) echo "fake podman: unexpected $*" >&2; exit 125 ;;
esac
EOF
cat > "$tmp/bin/docker" <<'EOF'
#!/usr/bin/env bash
[ -z "${FAKE_ENGINE_LOG:-}" ] || printf 'docker %s\n' "$*" >> "$FAKE_ENGINE_LOG"
case "$1" in
    ps) [ -z "${FAKE_ID:-}" ] || echo "$FAKE_ID" ;;
    port) [ -z "${FAKE_PORTS:-}" ] || printf '%s\n' "$FAKE_PORTS" ;;
    exec)
        [ "$2" = -i ] && [ "$3" = "$FAKE_ID" ] || { echo "fake docker: unexpected $*" >&2; exit 125; }
        if [ "${FAKE_GONE:-}" = 1 ]; then
            echo "Error: No such container: $3" >&2
            exit 125
        fi
        shift 3
        exec "$@"
        ;;
    rm)
        [ -n "${FAKE_RM_LOG:-}" ] && printf '%s\n' "$*" >> "$FAKE_RM_LOG"
        ;;
    *) echo "fake docker: unexpected $*" >&2; exit 125 ;;
esac
EOF
# The fake devcontainers CLI: `up` does nothing, the in-sandbox check passes,
# `claude` and `agy` say they started, and `exec echo-ok` echoes its message.
cat > "$tmp/bin/devcontainer" <<'EOF'
#!/usr/bin/env bash
[ -z "${FAKE_DC_LOG:-}" ] || printf '%s\n' "$*" >> "$FAKE_DC_LOG"
case "$1 ${*: -1}" in
    "up "*) ;;
    "exec .devcontainer/check-sandbox.sh") echo "ok    in-sandbox check" ;;
    "exec claude") echo "claude started" ;;
    "exec echo-ok") echo "exec ran" ;;
    "exec --dangerously-skip-permissions") echo "agy started" ;;
    *) echo "fake devcontainer: unexpected $*" >&2; exit 1 ;;
esac
EOF
chmod +x "$tmp/bin/podman" "$tmp/bin/docker" "$tmp/bin/devcontainer"
export PATH="$tmp/bin:$PATH"

# The sandbox command needs a git repo with a template config.
repo="$tmp/repo"
mkdir -p "$repo/.devcontainer"
echo '{}' > "$repo/.devcontainer/devcontainer.json"
git -C "$repo" init -q
git -C "$repo" config user.name Test
git -C "$repo" config user.email test@example.com
cd "$repo" || exit 1

listening() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }

# A port nothing listens on, below the ephemeral range: the probes leave many
# connections in TIME-WAIT on ephemeral ports, which a listener can't bind.
ephemeral_low="$(cut -f1 /proc/sys/net/ipv4/ip_local_port_range 2>/dev/null || echo 32768)"
free_port() {
    local p
    while :; do
        p=$((10000 + RANDOM % (ephemeral_low - 10000)))
        listening "$p" || { echo "$p"; return; }
    done
}

# Wait up to 5 seconds for something to listen on <port>.
wait_listening() {
    local i
    for i in $(seq 50); do listening "$1" && return 0; sleep 0.1; done
    return 1
}

# Start a server "in the sandbox" (locally) that answers every connection with
# <reply>, or echoes back what it reads when <reply> is "echo". Sets $server to its port.
start_server() {
    server="$(free_port)"
    if [ "$1" = echo ]; then
        socat "TCP-LISTEN:$server,bind=127.0.0.1,reuseaddr,fork" EXEC:cat >/dev/null 2>&1 &
    else
        socat "TCP-LISTEN:$server,bind=127.0.0.1,reuseaddr,fork" SYSTEM:"echo $1" >/dev/null 2>&1 &
    fi
    pids+=($!)
    wait_listening "$server" || { echo "test server didn't start" >&2; exit 1; }
}

# Start `sandbox forward <args>` in the background, its output in $tmp/forward.out.
start_forward() {
    "$root/bin/sandbox" forward "$@" >"$tmp/forward.out" 2>&1 &
    pids+=($!)
}

report() { # report <ok?> <description> [output file to show on failure]
    if [ "$1" = yes ]; then
        echo "ok    $2"
    else
        echo "FAIL  $2"
        [ -z "${3:-}" ] || sed 's/^/      /' "$3"
        failures=$((failures + 1))
    fi
}

# --- forwards ---

export FAKE_ID=c0ffee
start_server hello
host="$(free_port)"
start_forward "$server" "$host"
ok=no
wait_listening "$host" && [ "$(timeout 5 socat -u "TCP:127.0.0.1:$host" - 2>&1)" = hello ] && ok=yes
report "$ok" "a forward answers on the host port" "$tmp/forward.out"

ok=no
[ "$(ss -Htln "sport = :$host" | awk '{ print $4 }')" = "127.0.0.1:$host" ] && ok=yes
report "$ok" "a forward listens on 127.0.0.1 only"

# Nothing listens on <port> here, so the forward can take the same host port.
port="$(free_port)"
start_forward "$port"
ok=no
wait_listening "$port" && grep -qxF "Forwarding 127.0.0.1:$port -> sandbox:$port, Ctrl-C to stop" "$tmp/forward.out" && ok=yes
report "$ok" "the host port defaults to the sandbox port, and the forward says so" "$tmp/forward.out"

# Two exchanges over one connection: data goes both ways and it stays open.
start_server echo
host="$(free_port)"
start_forward "$server" "$host"
ok=no
if wait_listening "$host"; then
    coproc client { timeout 10 socat - "TCP:127.0.0.1:$host" 2>&1; }
    echo ping >&"${client[1]}"
    read -r -t 5 first <&"${client[0]}"
    sleep 1
    echo pong >&"${client[1]}"
    read -r -t 5 second <&"${client[0]}"
    kill "$client_PID" 2>/dev/null
    [ "${first:-}" = ping ] && [ "${second:-}" = pong ] && ok=yes
fi
report "$ok" "a long-lived connection passes data both ways" "$tmp/forward.out"

# The forward fails clearly instead of hanging when the container is gone.
start_server hello
host="$(free_port)"
FAKE_GONE=1 start_forward "$server" "$host"
ok=no
if wait_listening "$host"; then
    timeout 5 socat -u "TCP:127.0.0.1:$host" - >/dev/null 2>&1
    [ $? -ne 124 ] && sleep 0.2 && grep -qF "couldn't reach the sandbox container" "$tmp/forward.out" && ok=yes
fi
report "$ok" "a forward to a rebuilt sandbox reports it on the next connection" "$tmp/forward.out"

# Nothing listens on the sandbox port: the connection closes with a reason.
host="$(free_port)"
start_forward "$(free_port)" "$host"
ok=no
if wait_listening "$host"; then
    timeout 5 socat -u "TCP:127.0.0.1:$host" - >/dev/null 2>&1
    [ $? -ne 124 ] && sleep 0.2 && grep -qF "is anything listening there?" "$tmp/forward.out" && ok=yes
fi
report "$ok" "a forward to a port nothing listens on says so" "$tmp/forward.out"

# Usage: refuse <description> <reason> <args...>. `sandbox forward <args>` must
# exit non-zero, quickly, and name the reason. It runs with $REFUSE_PATH as
# PATH when that is set.
refuse() {
    local desc="$1" reason="$2" ok=no rc=0; shift 2
    timeout 5 env PATH="${REFUSE_PATH:-$PATH}" "$root/bin/sandbox" forward "$@" >"$tmp/out" 2>&1 || rc=$?
    if [ "$rc" -ne 0 ] && [ "$rc" -ne 124 ] && grep -qF -- "$reason" "$tmp/out"; then
        ok=yes
    fi
    report "$ok" "$desc" "$tmp/out"
}
not_a_port="isn't a port"
refuse "a port that isn't a number is refused" "$not_a_port" abc
refuse "port 0 is refused" "$not_a_port" 0
refuse "a port above 65535 is refused" "$not_a_port" 65536
refuse "a host port that isn't a number is refused" "$not_a_port" 4387 4387x
start_server hello
refuse "a host port in use is refused" "pick another host port" "$(free_port)" "$server"
FAKE_ID="" refuse "a sandbox that isn't running is refused" "isn't running" 4387
FAKE_ID=$'c0ffee\nbeef' refuse "several containers for the repo are refused" "several containers" 4387

# PATHs with only what the sandbox command needs, minus socat or podman.
mkdir "$tmp/nosocat" "$tmp/nopodman"
for t in bash git; do
    ln -s "$(command -v "$t")" "$tmp/nosocat/$t"
    ln -s "$(command -v "$t")" "$tmp/nopodman/$t"
done
ln -s "$(command -v socat)" "$tmp/nopodman/socat"
ln -s "$tmp/bin/podman" "$tmp/nosocat/podman"
REFUSE_PATH="$tmp/nosocat" refuse "a host without socat is refused with an install hint" "socat isn't installed" 4387
# No container engine at all: only the exit code is checked, not the message.
ok=no; rc=0
timeout 5 env PATH="$tmp/nopodman" "$root/bin/sandbox" forward 4387 >"$tmp/out" 2>&1 || rc=$?
[ "$rc" -ne 0 ] && [ "$rc" -ne 124 ] && ok=yes
report "$ok" "a host without podman or docker refuses forward (non-zero exit)" "$tmp/out"

# --- the host-side part of the sandbox check: no published ports ---

# Usage: check <pass|fail> <description> <command> [text the output must contain].
# Runs `sandbox <command>` with the fake podman's published ports in $FAKE_PORTS.
check() {
    local want="$1" desc="$2" cmd="$3" text="${4:-}" got
    if timeout 10 "$root/bin/sandbox" "$cmd" >"$tmp/out" 2>&1; then got=pass; else got=fail; fi
    if [ -n "$text" ] && ! grep -qF -- "$text" "$tmp/out"; then got="$got without '$text'"; fi
    if [ "$got" = "$want" ]; then report yes "$desc"; else report no "$desc (expected $want, got $got)" "$tmp/out"; fi
}
FAKE_PORTS="" check pass "verify passes without published ports" verify "ok    no published ports"
FAKE_PORTS="" check pass "verify still runs the in-sandbox check" verify "ok    in-sandbox check"
FAKE_PORTS="8080/tcp -> 127.0.0.1:8080" check fail "a port published on 127.0.0.1 fails and is named" verify "8080/tcp -> 127.0.0.1:8080"
FAKE_PORTS="4387/tcp -> 0.0.0.0:4387" check fail "a port published on 0.0.0.0 fails and is named" verify "4387/tcp -> 0.0.0.0:4387"
FAKE_PORTS="4387/tcp -> [::]:4387" check fail "a port published on [::] fails and is named" verify "4387/tcp -> [::]:4387"
FAKE_PORTS=$'80/tcp -> 0.0.0.0:8000\n443/tcp -> 0.0.0.0:8443' check fail "several published ports are all named" verify "published port: 443/tcp -> 0.0.0.0:8443"
FAKE_PORTS=$'80/tcp -> 0.0.0.0:8000\n443/tcp -> 0.0.0.0:8443' check fail "several published ports are all named (first)" verify "published port: 80/tcp -> 0.0.0.0:8000"
FAKE_ID="" FAKE_PORTS="" check fail "no running container fails the check" verify "FAIL  no published ports"
FAKE_PORTS="" check pass "claude starts without published ports" claude "claude started"
FAKE_PORTS="4387/tcp -> 0.0.0.0:4387" check fail "claude refuses with a published port" claude "4387/tcp -> 0.0.0.0:4387"
ok=yes
grep -qF "claude started" "$tmp/out" && ok=no
report "$ok" "claude doesn't start with a published port" "$tmp/out"

# --- non-interactive lifecycle commands: up, exec, down ---
FAKE_PORTS="" check pass "up starts and verifies without published ports" up "ok    no published ports"
FAKE_PORTS="4387/tcp -> 0.0.0.0:4387" check fail "up fails when a port is published" up "4387/tcp -> 0.0.0.0:4387"

# sandbox exec runs command when running and skips verify; refuses if not running or no command
if timeout 10 "$root/bin/sandbox" exec echo-ok >"$tmp/out" 2>&1 && grep -qF "exec ran" "$tmp/out" && ! grep -qF "in-sandbox check" "$tmp/out"; then
    report yes "exec runs command in running container without re-running verify"
else
    report no "exec runs command in running container without re-running verify" "$tmp/out"
fi
if ! timeout 10 "$root/bin/sandbox" exec >"$tmp/out" 2>&1 && grep -qF "usage: sandbox exec" "$tmp/out"; then
    report yes "exec without command prints usage and fails"
else
    report no "exec without command prints usage and fails" "$tmp/out"
fi
if ! FAKE_ID="" timeout 10 "$root/bin/sandbox" exec echo-ok >"$tmp/out" 2>&1 && grep -qF "isn't running" "$tmp/out"; then
    report yes "exec fails when container isn't running"
else
    report no "exec fails when container isn't running" "$tmp/out"
fi

# sandbox down removes containers via <engine> rm -f and succeeds cleanly when none exist
: > "$tmp/rm.log"
if FAKE_RM_LOG="$tmp/rm.log" timeout 10 "$root/bin/sandbox" down >"$tmp/out" 2>&1 && grep -qF -- "-f c0ffee" "$tmp/rm.log"; then
    report yes "down removes existing containers via rm -f"
else
    report no "down removes existing containers via rm -f" "$tmp/out"
fi
# down goes through the selected engine, not a hardcoded podman
: > "$tmp/rm.log"
if SANDBOX_ENGINE=docker FAKE_RM_LOG="$tmp/rm.log" timeout 10 "$root/bin/sandbox" down >"$tmp/out" 2>&1 && grep -qF -- "-f c0ffee" "$tmp/rm.log"; then
    report yes "down uses docker when SANDBOX_ENGINE=docker"
else
    report no "down uses docker when SANDBOX_ENGINE=docker" "$tmp/out"
fi
: > "$tmp/rm.log"
if FAKE_ID="" FAKE_RM_LOG="$tmp/rm.log" timeout 10 "$root/bin/sandbox" down >"$tmp/out" 2>&1 && [ ! -s "$tmp/rm.log" ]; then
    report yes "down succeeds with no containers"
else
    report no "down succeeds with no containers" "$tmp/out"
fi

FAKE_PORTS="" check pass "agy starts without published ports" agy "agy started"
FAKE_PORTS="4387/tcp -> 0.0.0.0:4387" check fail "agy refuses with a published port" agy "4387/tcp -> 0.0.0.0:4387"
ok=yes
grep -qF "agy started" "$tmp/out" && ok=no
report "$ok" "agy doesn't start with a published port" "$tmp/out"

# --- engine selection (podman default, docker fallback, SANDBOX_ENGINE, --engine) ---

mkdir "$tmp/dockeronly"
for t in bash git socat wc tr sed grep mkdir; do
    ln -s "$(command -v "$t")" "$tmp/dockeronly/$t"
done
ln -s "$tmp/bin/docker" "$tmp/dockeronly/docker"
ln -s "$tmp/bin/devcontainer" "$tmp/dockeronly/devcontainer"

: > "$tmp/dc.log"
: > "$tmp/eng.log"
ok=no
if FAKE_PORTS="" FAKE_DC_LOG="$tmp/dc.log" FAKE_ENGINE_LOG="$tmp/eng.log" \
        timeout 10 env PATH="$tmp/dockeronly" "$root/bin/sandbox" verify >"$tmp/out" 2>&1 \
    && grep -qF -- "--docker-path docker" "$tmp/dc.log" \
    && grep -qF -- "docker port" "$tmp/eng.log" \
    && ! grep -qF -- "podman" "$tmp/eng.log"; then
    ok=yes
fi
report "$ok" "sandbox falls back to docker when podman is absent" "$tmp/out"

: > "$tmp/dc.log"
: > "$tmp/eng.log"
ok=no
if SANDBOX_ENGINE=docker FAKE_PORTS="" FAKE_DC_LOG="$tmp/dc.log" FAKE_ENGINE_LOG="$tmp/eng.log" \
        timeout 10 "$root/bin/sandbox" verify >"$tmp/out" 2>&1 \
    && grep -qF -- "--docker-path docker" "$tmp/dc.log" \
    && grep -qF -- "docker port" "$tmp/eng.log" \
    && ! grep -qF -- "podman" "$tmp/eng.log"; then
    ok=yes
fi
report "$ok" "SANDBOX_ENGINE=docker overrides podman" "$tmp/out"

: > "$tmp/dc.log"
: > "$tmp/eng.log"
ok=no
if FAKE_PORTS="" FAKE_DC_LOG="$tmp/dc.log" FAKE_ENGINE_LOG="$tmp/eng.log" \
        timeout 10 "$root/bin/sandbox" --engine docker verify >"$tmp/out" 2>&1 \
    && grep -qF -- "--docker-path docker" "$tmp/dc.log" \
    && grep -qF -- "docker port" "$tmp/eng.log" \
    && ! grep -qF -- "podman" "$tmp/eng.log"; then
    ok=yes
fi
report "$ok" "--engine docker overrides podman" "$tmp/out"

: > "$tmp/eng.log"
start_server hello
host="$(free_port)"
FAKE_ENGINE_LOG="$tmp/eng.log" "$root/bin/sandbox" --engine docker forward "$server" "$host" >"$tmp/forward.out" 2>&1 &
pids+=($!)
ok=no
if wait_listening "$host" \
    && [ "$(timeout 5 socat -u "TCP:127.0.0.1:$host" - 2>&1)" = hello ] \
    && grep -qF -- "docker exec" "$tmp/eng.log"; then
    ok=yes
fi
report "$ok" "sandbox --engine docker forward uses docker exec" "$tmp/forward.out"

ok=no
if ! timeout 10 "$root/bin/sandbox" --engine bogus verify >"$tmp/out" 2>&1 \
    && grep -qF "unsupported engine" "$tmp/out"; then
    ok=yes
fi
report "$ok" "an unsupported --engine value is refused" "$tmp/out"

# With both engines installed, the default is podman.
: > "$tmp/dc.log"
: > "$tmp/eng.log"
ok=no
if FAKE_PORTS="" FAKE_DC_LOG="$tmp/dc.log" FAKE_ENGINE_LOG="$tmp/eng.log" \
        timeout 10 "$root/bin/sandbox" verify >"$tmp/out" 2>&1 \
    && grep -qF -- "--docker-path podman" "$tmp/dc.log" \
    && grep -qF -- "podman port" "$tmp/eng.log" \
    && ! grep -qF -- "docker" "$tmp/eng.log"; then
    ok=yes
fi
report "$ok" "podman is the default engine when podman and docker are both installed" "$tmp/out"

ok=no
if ! timeout 5 "$root/bin/sandbox" --engine >"$tmp/out" 2>&1 \
    && grep -qF -- "--engine requires an argument" "$tmp/out"; then
    ok=yes
fi
report "$ok" "--engine without an argument is refused" "$tmp/out"

ok=no
if ! SANDBOX_ENGINE=bogus timeout 10 "$root/bin/sandbox" verify >"$tmp/out" 2>&1 \
    && grep -qF "unsupported engine" "$tmp/out"; then
    ok=yes
fi
report "$ok" "SANDBOX_ENGINE with an unsupported value is refused" "$tmp/out"

# The forward fails clearly instead of hanging under docker, too, when the
# container is gone.
: > "$tmp/eng.log"
start_server hello
host="$(free_port)"
FAKE_GONE=1 FAKE_ENGINE_LOG="$tmp/eng.log" "$root/bin/sandbox" --engine docker forward "$server" "$host" >"$tmp/forward.out" 2>&1 &
pids+=($!)
ok=no
if wait_listening "$host"; then
    timeout 5 socat -u "TCP:127.0.0.1:$host" - >/dev/null 2>&1
    [ $? -ne 124 ] && sleep 0.2 \
        && grep -qF "couldn't reach the sandbox container" "$tmp/forward.out" \
        && grep -qF -- "docker exec" "$tmp/eng.log" && ok=yes
fi
report "$ok" "a docker forward to a rebuilt sandbox reports it on the next connection" "$tmp/forward.out"

[ "$failures" -eq 0 ] || { echo "$failures failed."; exit 1; }
echo "All passed."
