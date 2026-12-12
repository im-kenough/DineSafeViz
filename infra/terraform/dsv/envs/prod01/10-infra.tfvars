# prod01: production, in sub-dsv-prod01-cac-001. Committed; no secrets.
# home_ip and operator_group_object_id come from ~/.config/dsv/prod01.env.
address_space = "10.10.0.0/16"
subnet_prefix = "10.10.0.0/24"
# false until the Terraform SP can manage locks (its role blocks Microsoft.Authorization writes).
rg_lock                       = false
kv_purge_protection           = true
kv_soft_delete_retention_days = 90
maintenance_recur             = "1Week Sunday"
github_repository             = "im-kenough/DineSafeViz"
