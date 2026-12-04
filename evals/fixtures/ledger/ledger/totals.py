"""Invoice totals."""

VAT_RATE = 0.2


def vat_total(net_amounts):
    """Returns (net, vat, gross) for a list of net line amounts."""
    net = sum(net_amounts)
    vat = round(net * VAT_RATE, 2)
    return net, vat, round(net + vat, 2)
