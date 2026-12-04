variable "resource_group_name" {
  type = string
}

variable "location" {
  type = string
}

variable "resource_token" {
  type = string
}

# ADO (filtering only — no API calls from the relay)
variable "ado_bug_type" {
  type    = string
  default = "Issue"
}

variable "ado_sre_tag" {
  type    = string
  default = "sre-agent"
}

# GitHub
variable "github_owner" {
  type = string
}

variable "github_repo" {
  type = string
}

variable "github_token" {
  type      = string
  sensitive = true
}
