# key-vault module: a Key Vault, RBAC roles for its officers and users, and
# its secrets.

# Accepted Trivy finding AZU-0016 (purge protection): prod turns it on. It's off
# in stg, so a destroyed vault can be purged and rebuilt under the same name.
#trivy:ignore:AZU-0016
resource "azurerm_key_vault" "this" {
  name                          = var.name
  location                      = var.location
  resource_group_name           = var.resource_group_name
  tenant_id                     = var.tenant_id
  sku_name                      = "standard"
  rbac_authorization_enabled    = true
  purge_protection_enabled      = var.purge_protection_enabled
  soft_delete_retention_days    = var.soft_delete_retention_days
  public_network_access_enabled = true
  tags                          = var.tags

  # Only the subnet and your home IP get through. Key Vault stores an address
  # as /32, so writing it that way keeps plans clean.
  network_acls {
    bypass                     = "None"
    default_action             = "Deny"
    ip_rules                   = ["${var.allowed_ip}/32"]
    virtual_network_subnet_ids = var.allowed_subnet_ids
  }
}

resource "azurerm_role_assignment" "officers" {
  for_each             = var.secret_officers
  scope                = azurerm_key_vault.this.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = each.value.principal_id
  principal_type       = each.value.principal_type
}

resource "azurerm_role_assignment" "users" {
  for_each             = var.secret_users
  scope                = azurerm_key_vault.this.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = each.value.principal_id
  principal_type       = each.value.principal_type
}

# A new role assignment takes a minute or two to apply. Without this wait the
# first apply fails with 403 when it writes the secrets.
resource "time_sleep" "rbac" {
  create_duration = "90s"
  depends_on      = [azurerm_role_assignment.officers]
}

# crypto/rand, 62 symbols, 32 characters: about 190 bits. Letters and digits
# only, because scripts/fetch-secrets.sh puts some into URLs and .env files.
# Ephemeral, so the value goes to Key Vault through value_wo and is never in
# a plan or the state.
ephemeral "random_password" "secrets" {
  for_each = toset(var.secret_names)
  length   = 32
  special  = false
}

# Accepted Trivy finding AZU-0017 (expiry date): nothing rotates these on a
# schedule. Raise a secret's number in secret_versions to rotate it.
#trivy:ignore:AZU-0017
resource "azurerm_key_vault_secret" "this" {
  for_each     = toset(var.secret_names)
  name         = each.key
  key_vault_id = azurerm_key_vault.this.id
  content_type = "text/plain"
  value_wo     = ephemeral.random_password.secrets[each.key].result
  # Terraform sends value_wo only when this number changes.
  value_wo_version = lookup(var.secret_versions, each.key, 1)
  depends_on       = [time_sleep.rbac]
}
