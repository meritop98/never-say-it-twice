terraform {
  required_version = ">= 1.6"
}

provider "aws" {
  region = var.region
}

module "vpc" {
  source     = "../../modules/vpc"
  cidr_block = "10.20.0.0/16"
  az_count   = 2
  tags = {
    owner       = "platform"
    cost_center = "cc-114"
  }
}

module "assets_bucket" {
  source          = "../../modules/bucket"
  name            = "shop-assets-staging"
  expiration_days = 30
  tags = {
    owner       = "web"
    cost_center = "cc-201"
  }
}
