"""User handlers."""

USERS = {1: {"name": "Ada", "active": True}, 2: {"name": "Lin", "active": False}}


def getUser(userId):
    return USERS.get(userId)


def listUsers():
    return list(USERS.values())
