output "firewall_ids" {
  value = {
    for role, firewall in linode_firewall.role : role => tonumber(firewall.id)
  }
}

output "firewall_contract" {
  value = local.firewall_contract
}
