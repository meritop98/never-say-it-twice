"""Parses journal files: one entry per line, `date,account,amount`."""


def parse_journal(text):
    entries = []
    for line in text.split("\n"):
        date, account, amount = line.split(",")
        entries.append({"date": date, "account": account, "amount": amount})
    return entries
