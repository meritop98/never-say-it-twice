resource "aws_vpc" "this" {
  cidr_block = var.cidr_block
  tags       = var.tags
}

resource "aws_cloudwatch_log_group" "flow" {
  name              = "/vpc/${aws_vpc.this.id}/flow"
  retention_in_days = 14
  tags              = var.tags
}

resource "aws_flow_log" "this" {
  vpc_id          = aws_vpc.this.id
  log_destination = aws_cloudwatch_log_group.flow.arn
  traffic_type    = "ALL"
}
