#!/bin/sh
# While the init scripts run, the temporary mongod listens on 127.0.0.1 only. Asking through the
# container's own address succeeds only after the real server is up. ping needs no login.
address="$(hostname -i | cut -d' ' -f1)"
result="$(mongosh --quiet --host "$address" --eval 'db.adminCommand({ ping: 1 }).ok')"
[ "$result" = 1 ]
