variable "cluster_name" {
  type     = string
  nullable = false
}

variable "deployment_name" {
  type     = string
  nullable = false
}

variable "region" {
  type     = string
  nullable = false
}

variable "vpc_cidr" {
  type     = string
  nullable = false
}

variable "server_subnet_cidr" {
  type     = string
  nullable = false
}

variable "client_subnet_cidr" {
  type     = string
  nullable = false
}

variable "identity_tags" {
  type     = list(string)
  nullable = false

  validation {
    condition = (
      length(var.identity_tags) == 2 &&
      toset(var.identity_tags) == toset([
        "nomad-cluster:${var.cluster_name}",
        "nomad-deployment:${var.deployment_name}",
      ])
    )
    error_message = "identity_tags must contain the exact cluster and deployment identity tags."
  }
}
