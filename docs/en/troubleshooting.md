English | [繁體中文](../zh-TW/troubleshooting.md)

# Troubleshooting

This page is for maintainers and authors when something fails: how to find the real error behind an instance that does not start, and the limits that are known and on purpose.

## Instance creation fails

When instance creation fails, CTFd shows only "Scenario does not match specification.". The real error is in chall-manager:

```
cd /opt/challsmith
docker compose -p challsmith logs chall-manager
docker compose -p challsmith exec chall-manager ls /var/lib/pulumi/logs
```

The Pulumi logs are in the `cm-pulumi` volume, mounted at `/var/lib/pulumi` in chall-manager. Typical causes are a wrong `additional` key (the scenario reports which one), an image that was not pushed to `localhost:5000`, and a missing Pulumi docker plugin.

## The link appears before a service is ready

The instance link is given even when a container was not healthy yet, so a service can still be starting when a player opens it. Check these:

- The service's `HEALTHCHECK`: whether its image has one, and its `--start-period` (see [Waiting for healthy containers](authoring.md#waiting-for-healthy-containers)).
- The wait limit on the Settings page. Waiting stops when it is reached, and 0 turns waiting off.
- Docker's own health log for the container:

```
docker ps --filter name=challenge-
docker inspect -f '{{json .State.Health}}' <container>
```

The first command finds the container. The second shows its health status and the output of the last checks.

## The link appears only after a reload

After Launch the challenge the button shows Waiting..., then turns into Launch an instance without a link, and the browser console shows `TypeError: NetworkError when attempting to fetch resource.` Reloading the page once the instance is up shows the link.

Firefox on the VM does this. Starting an instance creates Docker networks on the VM, Firefox takes that for a change of network and closes every request that then gets no data for 5 seconds. The launch request gets no data until the instance is up, so it is cut whenever the start needs more than 5 seconds after the networks appear: on a slow VM, or while the link waits for a healthy container. The instance is created all the same.

`sudo ./install.sh` turns this detection off with a Firefox policy: `network.notify.changed` is false in `/etc/firefox/policies/policies.json`. Restart Firefox afterwards; `about:policies` lists the policy once it is active. Chromium is not affected.

## Docker does not start

Docker does not start unless the instance firewall's table is loaded. Check:

```
systemctl status challsmith-instance-firewall
sudo nft list table inet challsmith_instances
```

Run `sudo ./install.sh` to install the unit and the rules again.

Docker checks the table only when it starts. While Docker runs, `nft flush ruleset`, `nft delete table inet challsmith_instances`, or a start or restart of `nftables.service` with Ubuntu's default `/etc/nftables.conf` (it starts with `flush ruleset`) removes the table, and running instances are no longer restricted. A full flush also removes Docker's own rules and the `ops` firewall. Do not enable or start `nftables.service` with its default configuration. To restore the rules, run the commands below, then check the result with `sudo tests/ops-isolation.sh`:

- If only the challsmith tables (`inet challsmith_instances`, `inet challsmith_ops`) are gone, run `sudo systemctl restart challsmith-instance-firewall challsmith-ops-firewall`. Connections that an instance or `ops` opened while a table was missing are cut when it is loaded again.
- After a full flush or a start of `nftables.service`, run that command, then `sudo systemctl restart docker`, which resets running instances.

On Alpine, the OpenRC service `challsmith-firewall` loads the rules, and Docker does not start unless that service has started: `rc-service challsmith-firewall status` shows it. After a full flush or a start of Alpine's `nftables` service, run `rc-service challsmith-firewall reload`, which loads the instance firewall again (and, after `finalize.sh`, the firewall that blocks the internet), then `rc-service docker restart`, which resets running instances.

A challenge that needs the internet is not supported, by design (see [The instance firewall](security.md#the-instance-firewall)).

## AppArmor is not on after the reboot

On Alpine, `cat /sys/module/apparmor/parameters/enabled` prints `Y` once AppArmor is on. When it does not:

- If the install ended with `AppArmor is not turned on: fix the error above first.`, its last step failed, and the lines above it say why and what to do. Fix the cause, run `./install.sh` again and reboot.
- If the install reported no error, check that the kernel got the parameter: `cat /proc/cmdline` should show `apparmor` in `lsm=`. If it does not, run `./install.sh` again and reboot: as long as AppArmor is off, every run of `install.sh` writes GRUB's configuration again.

## The VM does not boot with GRUB

On Alpine, the installer turns AppArmor on through GRUB only, which Alpine installs on a VM with UEFI firmware. With another boot loader, the last step prints `This system does not boot with GRUB` and the `lsm=` parameter to add, and the install ends with a non-zero exit code after all its other steps. Add that parameter to the kernel parameters of your boot loader and reboot, or install Alpine again on a VM with UEFI firmware.

## The root file system cannot be made read-only

Step 5 of `finalize.sh` stops the services and makes the root file system read-only for zerofree. When a process still writes to it, `finalize.sh` stops with `Step 5 failed: the root file system cannot be made read-only`. The services are stopped by then: reboot to start them again, then run `./finalize.sh` again before you start anything else on the VM. If it fails again, stop the service that writes to the disk first (`rc-status` lists the services that run).

## Known limitations

1. Instances do not survive a VM reboot or a Docker restart, on purpose. Docker may give a restarted container a new host port, which would leave CTFd showing a dead connection URL.
   - So instance containers are created with restart policy `no`.
   - At boot and whenever Docker (re)starts, `challsmith-boot-reset.service` (installed and enabled by `install.sh`, script `infra/boot/reset-instances.sh`) waits up to five minutes for the api and chall-manager, then runs `cleanup.sh --instances-only --yes`.
   - Every chall-manager instance and leftover `challenge-*` container, network and volume is deleted, while CTFd users and web sessions are kept.
   - A trainee opens a new instance afterwards, and its flag changes.
   - Right after boot, wait until the reset has finished (`systemctl status challsmith-boot-reset`) before opening instances, because one started during the reset may be deleted.
   - A failure of the unit is logged in the journal (`journalctl -u challsmith-boot-reset`) and does not stop other services.
   - On Alpine, the OpenRC service `challsmith-boot` runs the same reset in the background, and its log is `/var/log/challsmith-boot-reset.log`.
2. php single-container challenges use `php -S`, which is single-threaded. That is fine for one trainee per VM.
3. Anyone with the vmdk or the OVA can get root. Dynamic flags only stop trainees from copying each other's flags. The writeup and the oral check are the real control.
4. An import preview is kept in the api's memory for 30 minutes, so after the api restarts you must run the preview again.
5. The web app answers only to the Host names in `WEB_ALLOWED_HOSTS` (default `localhost:3000,127.0.0.1:3000`), which stops DNS rebinding. If you reach the VM by another name, add it in `challsmith.env` (comma separated); any other Host gets 421.
6. The web app has one account, and it signs in to CTFd with the CTFd admin account, so the two passwords must be kept in step.
7. When a challenge has an instance that failed to start (for example a listen address that is not on the VM, or an image that cannot be pulled), deleting the challenge can leave its other running instances behind (chall-manager v0.6.7).
   The cleanup page's instance step, a reboot, or `sudo ./cleanup.sh --instances-only` removes them.
