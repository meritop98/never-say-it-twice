variable "name" {
  type = string
}

variable "expiration_days" {
  type = number
}

variable "tags" {
  type = map(string)
}
