variable "resource_group_name" {
  type = string
}

variable "location" {
  type = string
}

variable "resource_token" {
  type = string
}

variable "key_vault_id" {
  type = string
}

variable "app_insights_connection_string" {
  type = string
}

# ADO
variable "ado_org" {
  type = string
}

variable "ado_project" {
  type = string
}

variable "ado_pat" {
  type      = string
  sensitive = true
}

variable "ado_bug_type" {
  type    = string
  default = "Bug"
}

variable "ado_story_type" {
  type    = string
  default = "User Story"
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

# Coding agent
variable "coding_agent_url" {
  type = string
}

variable "coding_agent_key" {
  type      = string
  sensitive = true
}

variable "coding_agent_model" {
  type    = string
  default = "gpt-4o"
}
