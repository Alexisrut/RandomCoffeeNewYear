import random
from typing import List, Tuple

from plugin.user import User, confirmed_participants

already_matched: List[Tuple[User, User]] = []


def Shuffle() -> List[Tuple[User, User]]:
    users = confirmed_participants()
    random.shuffle(users)
    pairs = []
    previous = {
        frozenset((first.user_id, second.user_id))
        for first, second in already_matched if second is not None
    }

    single = users.pop() if len(users) % 2 else None

    def pair_users(prefer, avoid_repeats=True):
        remaining = []
        while users:
            user = users.pop()
            for index, other in enumerate(users):
                ids = frozenset((user.user_id, other.user_id))
                if prefer(user, other) and (not avoid_repeats or ids not in previous):
                    pairs.append((user, users.pop(index)))
                    break
            else:
                remaining.append(user)
        users.extend(remaining)

    pair_users(lambda first, second: first.gender != second.gender)
    pair_users(lambda first, second: first.age == second.age)
    pair_users(lambda first, second: True)
    pair_users(lambda first, second: True, avoid_repeats=False)
    if single is not None:
        pairs.insert(0, (single, None))

    already_matched.extend(pairs)
    return pairs
