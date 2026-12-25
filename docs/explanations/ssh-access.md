# About SSH access to the VMs

The `make` targets set up SSH for you without ever editing your own `~/.ssh/config`. This page explains how, and why.

```mermaid
flowchart LR
    main["~/.ssh/config<br/>yours, never edited"] -->|"Include ~/.ssh/config.d/*"| part["~/.ssh/config.d/dsv-stg01<br/>written by make dsv-vms"]
    part -->|checks against| keys["~/.config/dsv/stg01.known_hosts<br/>the VM's host key"]
```

## Separate files keep your settings safe

- `make dsv-vms` writes one file per environment, with the VM's address, user and key.
- `make destroy-dsv-vms` deletes it.
- Both only touch their own files, so a bug in the scripts can't break your other SSH hosts.

The `Include` line has to come first in `~/.ssh/config`. SSH keeps the first value it finds for each setting, so an `Include` further down can be ignored.

## The host key is checked, not trusted

Normally SSH asks you to accept a new server's key the first time you connect, and most people type `yes` without checking. That's when someone could pretend to be the server.

`make dsv-vms` avoids that question. It reads the VM's host key through the Azure API, which is already a trusted channel, and saves it. SSH then refuses any other key.

This is also why a rebuilt VM needs `make dsv-vms` again: it has a new key and a new IP address.
