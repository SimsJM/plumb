# Plumb

Plumb keeps several Pi-hole instances showing the same blocking behaviour. It detects where they differ, and a person reviews each difference and resolves it.

## Language

### Instances

**Instance**:
One Pi-hole server that Plumb watches.
_Avoid_: node, server, host

**Primary**:
The one Instance that is the source of truth, and the only place edits are meant to be made. There is always exactly one. Changing it swaps it with a Replica, which becomes the new Primary.
_Avoid_: master, source, leader

**Replica**:
Any Instance other than the Primary, expected to match it.
_Avoid_: secondary, slave, target, follower

**Setup**:
Entering the Primary and Replicas that Plumb watches, and proving each one returns data. It's offered only while no Primary is configured, or while the stored Pi-hole passwords can't be read.
_Avoid_: onboarding, install, wizard

### What is compared

**Shared setting**:
A category of Pi-hole configuration that must be identical on every Instance: blocklists, domain rules, groups, clients, local DNS records and CNAMEs.
_Avoid_: synced config

**Host setting**:
Configuration that belongs to one Instance and is never compared or changed, such as interfaces, DHCP, the web server and upstream DNS servers.
_Avoid_: local config, excluded config

**Item**:
A single entry within a Shared setting, recognised across Instances by its identity (for example a blocklist by its URL and type, or a group by its name).
_Avoid_: record, entry, row

### Differences

**Check**:
A read-only comparison of every Replica against the Primary.
_Avoid_: scan, sync, poll

**Drift**:
An Item that is missing, extra or different on a Replica compared with the Primary.
_Avoid_: diff, mismatch, out-of-sync

**In step**:
The state of a Replica with no Drift.
_Avoid_: in sync, synced, healthy

**Conflict**:
Drift on the same Item that differs between two or more Replicas.
_Avoid_: collision, split

**Login failed**:
The state of an Instance that answered but rejected Plumb's app password, so it wasn't Checked. Unlike Unreachable, the fix is the password, not the network.
_Avoid_: auth error, unauthorized, unreachable

### Resolving differences

**Revert**:
Resolving Drift by rewriting the Replica's Item to match the Primary.
_Avoid_: sync, restore, push

**Promote**:
Resolving Drift by writing the Replica's version of an Item to the Primary. It isn't allowed for a Conflict.
_Avoid_: pull, adopt, accept

**History**:
The record of every Revert, Promote and Undo, holding each Item's state before and after.
_Avoid_: audit trail, changelog, log

**Undo**:
Writing an Item back to its before-state from a History entry, on the Instance where that change was made.
_Avoid_: rollback, restore

**Auto-revert**:
An opt-in mode in which Drift on a Replica is reverted without a person reviewing it.
_Avoid_: auto-sync, auto-apply
