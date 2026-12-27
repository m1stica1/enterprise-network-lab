# FRR drift audit

After the lab starts, run the following from the repository root on a Linux
controller with `ansible-core` and the Docker CLI. Use the same Docker context
that runs the lab. Only built-in Ansible modules are required.

```sh
ansible-playbook -i ansible/inventory.yml ansible/audit.yml
```

Each inventory host maps to one local container. The controller reads the
SHA-256 of `routers/<host>.conf` and runs three read-only commands inside
that container. It checks the checksum of `/etc/frr/frr.conf`, asks
`vtysh --dryrun` to parse it, then verifies that the expected daemons answer
`show daemons`. The checks run even in Ansible check mode.

A healthy run reports five hosts with `changed=0` and `failed=0`. A missing
container, a mismatched file (including whitespace), a parser error or a
missing daemon makes the playbook exit with an error. The audit never
restarts FRR or writes to a router.

## Rehearse a mismatch safely

Use a temporary reference for West. The deployed router and tracked files
remain untouched. The first playbook run should fail and print two different
digests. The second uses the original reference and should pass.

```sh
ref=$(mktemp)
cp routers/west.conf "$ref"
printf '\n! temporary audit example\n' >> "$ref"
ansible-playbook -i ansible/inventory.yml ansible/audit.yml --limit west -e "source=$ref"
rm "$ref"
ansible-playbook -i ansible/inventory.yml ansible/audit.yml --limit west
```

This compares **startup files**. A change made only in running memory
can escape the audit. Inspect `vtysh -c 'show running-config'` in the
affected container and check the [route and neighbor tables](../routers/README.md)
before deciding whether to rebuild the lab.

## Local acceptance

The controller used Ansible Core 2.22.1 and Docker CLI 29.10.2. The tests
used the running Containerlab routers. Only the controller's temporary
copy changed between runs.

| Reference | Scope | Result |
|---|---|---|
| Checkout | All five routers | Each reported `ok=6 changed=0 unreachable=0 failed=0` |
| Temporary copy with the extra comment | West | Exit 2, one failed assertion, FRR parser exit 0, no missing daemons |
| Checkout, `--check` | West | `ok=6 changed=0 unreachable=0 failed=0` |

During the failing check, the temporary file's SHA-256 started with
`9466b4f0c7ca`. The deployed file still started with `779cb11f7ac7`.
