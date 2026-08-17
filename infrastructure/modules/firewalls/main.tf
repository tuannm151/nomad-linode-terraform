resource "linode_firewall" "role" {
  for_each = local.firewall_contract

  label           = each.value.label
  tags            = each.value.tags
  inbound_policy  = each.value.inbound_policy
  outbound_policy = each.value.outbound_policy

  dynamic "inbound" {
    for_each = each.value.inbound
    content {
      label    = inbound.value.label
      action   = inbound.value.action
      protocol = inbound.value.protocol
      ports    = inbound.value.ports
      ipv4     = inbound.value.ipv4
    }
  }
}
