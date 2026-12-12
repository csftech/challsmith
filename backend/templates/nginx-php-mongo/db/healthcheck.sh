#!/bin/sh
# While the init scripts run, the temporary mongod listens on 127.0.0.1 only, so a connect to the
# container's own address succeeds only after the real server is up. A TCP connect costs almost no
# CPU or memory and needs no login; a mongosh probe costs about 2 s of the 0.5 CPU and stays running
# when Docker's timeout kills only the probe's shell.
address=
for candidate in $(hostname -i); do
  case "$candidate" in
    127.*|::1) ;;
    *) address=$candidate; break ;;
  esac
done
# a loopback address would reach the init-time mongod, so without another one stay unhealthy
[ -n "$address" ] || exit 1
# the connect must end on its own before Docker's 5 s timeout, which kills only this shell
timeout 2 bash -c 'exec 3<>"/dev/tcp/$1/27017"' _ "$address"
