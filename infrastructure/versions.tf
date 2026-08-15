terraform {
  required_version = ">= 1.15.5, < 1.16.0"

  required_providers {
    linode = {
      source  = "linode/linode"
      version = "= 4.2.0"
    }
    cloudflare = {
      source  = "cloudflare/cloudflare"
      version = "= 5.22.0"
    }
  }
}
