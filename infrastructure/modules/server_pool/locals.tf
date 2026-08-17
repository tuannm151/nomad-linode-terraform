locals {
  identity_tags = sort(distinct(var.identity_tags))
}
