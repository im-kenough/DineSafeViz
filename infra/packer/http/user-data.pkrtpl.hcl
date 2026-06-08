#cloud-config
autoinstall:
  version: 1
  locale: en_US.UTF-8
  keyboard:
    layout: us
  identity:
    hostname: ubuntu-server
    password: "$6$REDACTED"
    realname: adm-ubuntu
    username: adm-ubuntu
  ssh:
    install-server: true
    allow-pw: true
  storage:
    layout:
      name: direct
  user-data:
    package_upgrade: true
    packages:
      - qemu-guest-agent
      - cloud-init
    users:
      - name: adm-ubuntu
        ssh_authorized_keys:
          - ${ssh_key}
