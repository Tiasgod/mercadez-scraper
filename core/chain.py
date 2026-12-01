"""Do not immediately retry a critical, blocked or stagnant cycle."""
import json
import sys


def should_chain(before, after):
    return (after.get('outcome') == 'PARTIAL'
            and not after.get('blocked_reason')
            and after.get('resumable_tasks', 0) > 0
            and (after.get('pages', 0) > before.get('pages', 0)
                 or after.get('tasks', {}).get('DONE', 0) > before.get('tasks', {}).get('DONE', 0)))


if __name__ == '__main__':
    with open(sys.argv[1], encoding='utf-8') as a, open(sys.argv[2], encoding='utf-8') as b:
        raise SystemExit(0 if should_chain(json.load(a), json.load(b)) else 1)
