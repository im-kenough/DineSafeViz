# stg02: throwaway env for make dsv-iac-e2e, in sub-dsv-stg01-cac-001. Committed; no secrets.
# home_ip and operator_group_object_id come from ~/.config/dsv/stg02.env.
address_space                 = "10.20.0.0/16"
subnet_prefix                 = "10.20.0.0/24"
rg_lock                       = false
kv_purge_protection           = false
kv_soft_delete_retention_days = 7
maintenance_recur             = "1Week Saturday"
github_repository             = "im-kenough/DineSafeViz"
