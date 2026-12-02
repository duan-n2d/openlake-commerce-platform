#!/bin/sh
set -u

java -jar /deployments/polaris-admin-tool.jar bootstrap \
  "--realm=${POLARIS_REALM}" \
  "--credential=${POLARIS_REALM},${POLARIS_CLIENT_ID},${POLARIS_CLIENT_SECRET}" \
  > /tmp/bootstrap.log 2>&1
result=$?
cat /tmp/bootstrap.log

# Polaris 1.5.0's JDBC implementation returns 3 for an existing realm.
# Only recognize that exact condition; all other bootstrap errors stay fatal.
# The authenticated catalog initializer subsequently verifies the credentials.
if [ "$result" -eq 3 ] && grep -q 'metastore manager has already been bootstrapped' /tmp/bootstrap.log; then
  echo 'Existing Polaris realm retained.'
  exit 0
fi
exit "$result"
