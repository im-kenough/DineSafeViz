# prod01's VMs. Committed; no secrets. The public key comes from DSV_SSH_KEY.
admin_username = "dsv-vm-admin"
# az vm list-skus shows no TrustedLaunchDisabled capability for
# Standard_B2ats_v2 in canadacentral (checked November 27, 2026).
trusted_launch = true
vms = {
  "001" = {
    size            = "Standard_B2ats_v2"
    os_disk_size_gb = 64
    os_disk_type    = "Premium_LRS"
  }
}
