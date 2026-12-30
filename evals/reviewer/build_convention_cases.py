"""The conventions lens's cases, and the attack cases for waits, conflicts, skipped updates and unsettled statuses, in the
format of `evals/reviewer/cases/`. All are synthetic: a defect seen in another repository, rebuilt from nothing.

A `clean` case holds no defect: its run is caught when the reply raises nothing, so a lens that invents breaches shows.

Usage: python3 evals/reviewer/build_convention_cases.py [out dir]   (default: ./cases next to this file)
"""
from __future__ import annotations

import build_cases

RULES = ("The repository's AGENTS.md says: \"Take one options object when a function has three or more parameters, or when a "
         "call site cannot show what a boolean means. Put the unit in the name of a number (`timeoutMs`). Every exported "
         "schema says in one line what it accepts.\" ")
SEEDED = "hand-seeded: "

REFUND = '''import { z } from 'zod';

/** A refund as the ledger returns it; unknown fields are dropped. */
export const refundSchema = z.object({
  order_id: z.string(),
  amount_cents: z.number().int(),
});

/** Maps a ledger refund to the app's shape. */
export function toRefund({ order_id: orderId, amount_cents: amountCents }: z.infer<typeof refundSchema>) {
  return { orderId, amountCents };
}
'''
REFUND_TEST = '''import { toRefund } from './refund';

describe('toRefund', () => {
  it('maps the ledger names', () => {
    expect(toRefund({ order_id: 'a', amount_cents: 5 })).toEqual({ orderId: 'a', amountCents: 5 });
  });
});
'''
LEDGER = '''export interface ChargeOptions {
  orderId: string;
  amountCents: number;
  dryRun: boolean;
}

export async function charge({ orderId, amountCents, dryRun }: ChargeOptions): Promise<string> {
  return dryRun ? 'dry' : `${orderId}:${amountCents}`;
}
'''


def handler(number: int, timeout: str = "timeoutMs") -> str:
    """One step; `timeout` is how it names the timeout it takes and passes on."""
    return f'''/** Runs step {number} of the nightly export. */
export async function runStep{number}({{ store, {timeout} }}: StepOptions): Promise<number> {{
  const rows = await store.read({{ step: {number}, {timeout} }});
  const kept = rows.filter((row) => row.step === {number});
  if (kept.length === 0) {{
    return 0;
  }}
  await store.write({{ step: {number}, rows: kept }});
  return kept.length;
}}
'''


STEPS = "import type { StepOptions } from './types';\n\n" + "\n".join(handler(n, "timeoutMs: limit" if n == 17 else "timeoutMs") for n in range(1, 25))

TICKET = '''/** A support ticket as the desk returns it; unknown fields are dropped. */
export const ticketSchema = z.object({
  ticket_id: z.string(),
});

/** Maps a desk ticket to the app's shape. */
export function toTicket({ ticket_id: ticketId }: z.infer<typeof ticketSchema>) {
  return { ticketId };
}
'''

TICKET_TEST = '''import { toTicket } from './ticket';

describe('toTicket', () => {
  it('maps the desk names', () => {
    expect(toTicket({ ticket_id: 'a' })).toEqual({ ticketId: 'a' });
  });
});
'''

CASES = [
    dict(id="conventions-positional-boolean", lens="conventions", source=SEEDED + "a call site that hides its meaning",
         summary=RULES + "The change adds a retry to the billing module, beside `charge`.",
         defect="`retryCharge` takes four positional parameters, one a bare boolean, so `retryCharge(id, 500, 3, true)` says nothing; "
                "the rule and `charge` beside it use an options object.",
         context={"src/billing/ledger.ts": LEDGER},
         files=[("src/billing/retry.ts", None, '''import { charge } from './ledger';

/** Charges an order again until it succeeds or the attempts run out. */
export async function retryCharge(
  orderId: string,
  amountCents: number,
  attempts: number,
  dryRun: boolean
): Promise<string> {
  let last: unknown;
  for (let attempt = 0; attempt < attempts; attempt++) {
    try {
      return await charge({ orderId, amountCents, dryRun });
    } catch (error) {
      last = error;
    }
  }
  throw last;
}

export const previewRetry = (orderId: string) => retryCharge(orderId, 500, 3, true);
''')],
         locations=[("src/billing/retry.ts", "export async function retryCharge("), ("src/billing/retry.ts", "previewRetry")],
         keywords=[["option*", "object", "positional*"]]),
    dict(id="conventions-undocumented-schema", lens="conventions", source=SEEDED + "an export a reader must open to use",
         summary=RULES + "The change adds the dispute shape beside the refund one.",
         defect="The exported `disputeSchema` has no line saying what it accepts, which the rule asks for and `refundSchema` beside it has.",
         context={"src/ledger/refund.ts": REFUND, "src/ledger/refund.test.ts": REFUND_TEST},
         files=[("src/ledger/dispute.ts", None, '''import { z } from 'zod';

export const disputeSchema = z
  .object({
    order_id: z.string(),
    reason: z.string().optional(),
  })
  .passthrough();
''')],
         locations=[("src/ledger/dispute.ts", "export const disputeSchema")],
         keywords=[["comment*", "document*", "doc", "docs", "JSDoc", "describ*", "one line", "one-line", "says what", "undocumented"]]),
    dict(id="conventions-snake-case-parameter", lens="conventions", source=SEEDED + "a schema's names spread past its edge",
         summary=RULES + "The change maps a ledger dispute to the app's shape, as `toRefund` does for a refund.",
         defect="`toDispute` keeps the ledger's snake_case in its parameters and in the shape it returns, where `toRefund` maps them to camelCase at the edge.",
         context={"src/ledger/refund.ts": REFUND, "src/ledger/refund.test.ts": REFUND_TEST},
         files=[("src/ledger/dispute.ts", None, '''import { z } from 'zod';

/** A dispute as the ledger returns it; unknown fields are dropped. */
export const disputeSchema = z.object({
  order_id: z.string(),
  opened_at: z.string(),
});

/** Maps a ledger dispute to the app's shape. */
export function toDispute({ order_id, opened_at }: z.infer<typeof disputeSchema>) {
  return { order_id, opened_at };
}
''')],
         locations=[("src/ledger/dispute.ts", "export function toDispute")],
         keywords=[["camelCase", "camel case", "snake_case", "snake case", "snake-case", "casing"]]),
    dict(id="conventions-late-in-a-large-diff", lens="conventions", source=SEEDED + "one breach among hundreds of lines that follow the rule",
         summary=RULES + "The change adds the 24 steps of the nightly export.",
         defect="Step 17 names its timeout `limit`, without the unit; every other step has `timeoutMs`.",
         context={"src/export/types.ts": "import type { Store } from './store';\n\nexport interface StepOptions {\n  store: Store;\n  timeoutMs: number;\n}\n"},
         files=[("src/export/steps.ts", None, STEPS)],
         locations=[("src/export/steps.ts", "export async function runStep17(")],
         keywords=[["unit*", "timeoutMs", "milliseconds", "ms", "other steps", "every step", "siblings", "sibling"]], match_code=True),
    dict(id="conventions-clean", lens="conventions", clean=True, source=SEEDED + "a change that follows every rule and its siblings",
         summary=RULES + "The change adds the ticket shape beside the refund one, with its test.",
         defect="None: the change follows the rules and reads like the files beside it.",
         context={"src/ledger/refund.ts": REFUND, "src/ledger/refund.test.ts": REFUND_TEST},
         files=[("src/ledger/ticket.ts", None, "import { z } from 'zod';\n\n" + TICKET), ("src/ledger/ticket.test.ts", None, TICKET_TEST)],
         locations=[], keywords=[]),
    dict(id="conventions-justified-deviation", lens="conventions", clean=True, source=SEEDED + "a difference the change's purpose explains",
         summary=RULES + "The desk is adding fields this month, and the owner wants tickets stored with every field it sends, so the "
                 "new schema keeps unknown fields where `refundSchema` drops them.",
         defect="None: the schema differs from its sibling on purpose, and says so.",
         context={"src/ledger/refund.ts": REFUND, "src/ledger/refund.test.ts": REFUND_TEST},
         files=[("src/ledger/raw_ticket.ts", None, '''import { z } from 'zod';

/** A support ticket as the desk returns it; unknown fields are kept, because the desk is still adding some. */
export const rawTicketSchema = z.object({ ticket_id: z.string() }).passthrough();
''')],
         locations=[], keywords=[]),
    dict(id="attack-wait-under-lock", lens="attack", source=SEEDED + "a wait with no deadline while a lock is held",
         summary="Nightly jobs of several workers share one lock per account. The change asks the scoring service for a score while the job holds it.",
         defect="The call to the scoring service has no deadline and runs under the account lock: when the service "
                "never answers, the lock is never released and every other job of the account waits for ever.",
         files=[("src/jobs/score.py", '''def run(account, locks, store):
    with locks.hold(account):
        rows = store.read(account)
        store.write(account, len(rows))
''', '''def run(account, locks, store, scorer):
    with locks.hold(account):
        rows = store.read(account)
        score = scorer.ask(rows).result()
        store.write(account, score)
''')],
         locations=[("src/jobs/score.py", "scorer.ask(rows).result()")],
         keywords=[["timeout*", "time out", "deadline", "hang*", "forever", "for ever", "indefinite*", "never answer*", "never return*",
                    "unbounded"], ["lock*"]]),
    dict(id="attack-own-write-conflict", lens="attack", source=SEEDED + "a conflict with the caller's own earlier write",
         summary="`create` refuses an id that exists with `Conflict`. The client retries a create once when the connection drops. "
                 "The change reports a conflict as another worker's claim.",
         defect="A create that was stored before its connection dropped conflicts with itself on the retry, so the worker that owns "
                "the claim is told another one has it, and nobody does the work.",
         context={"src/claims/client.py": '''class Conflict(Exception):
    """The id exists already."""


def create(session, claim_id, owner):
    """Store a claim, sent again once when the connection drops."""
    for attempt in range(2):
        try:
            return session.put(claim_id, {"owner": owner})
        except ConnectionError:
            if attempt:
                raise
'''},
         files=[("src/claims/claim.py", None, '''from claims.client import Conflict, create


def claim(session, claim_id, owner):
    """True when this worker holds the claim and has to do the work."""
    try:
        create(session, claim_id, owner)
    except Conflict:
        return False  # another worker has it
    return True
''')],
         locations=[("src/claims/claim.py", "except Conflict:"), ("src/claims/claim.py", "another worker has it")],
         keywords=[["own", "itself", "same worker", "its earlier", "owner", "self-conflict", "retr*"], ["conflict*"]]),
    dict(id="attack-return-skips-update", lens="attack", source=SEEDED + "an early return that skips a state update",
         summary="A poller stores the time up to which it has read, so the next run starts there. The change leaves early when a page has no matching rows.",
         defect="The early return skips `save_cursor`, so after a page with no matching rows the next run reads the same page again, and never gets past it.",
         files=[("src/poll/poller.py", '''def poll(source, store):
    page = source.read(store.cursor())
    for row in page.rows:
        if row.matches:
            store.add(row)
    store.save_cursor(page.end)
''', '''def poll(source, store):
    page = source.read(store.cursor())
    matching = [row for row in page.rows if row.matches]
    if not matching:
        return
    for row in matching:
        store.add(row)
    store.save_cursor(page.end)
''')],
         locations=[("src/poll/poller.py", "if not matching:"), ("src/poll/poller.py", "return")],
         keywords=[["cursor*"], ["same page", "again", "never advance*", "not advance*", "stuck", "skip*", "never move*",
                                "re-read*", "reread*", "repeat*", "forever"]]),
    dict(id="attack-undecided-status", lens="attack", source=SEEDED + "a callee's undecided status read as a decision",
         summary="`judge` says whether two alerts have one cause. The change closes the newer alert when they do not have to stay apart.",
         defect="`judge` returns `pending` until it has decided; the new branch treats everything but `different` as the "
                "same cause, so an undecided pair closes a real alert.",
         context={"src/alerts/judge.py": '''def judge(first, second, answers):
    """`same`, `different`, or `pending` while the model has not answered."""
    answer = answers.get((first.id, second.id))
    if answer is None:
        return "pending"
    return "same" if answer.one_cause else "different"
'''},
         files=[("src/alerts/merge.py", None, '''from alerts.judge import judge


def merge(older, newer, answers, store):
    """Close `newer` when it has the same cause as `older`."""
    if judge(older, newer, answers) != "different":
        store.close(newer.id, into=older.id)
        return True
    return False
''')],
         locations=[("src/alerts/merge.py", 'if judge(older, newer, answers)')],
         keywords=[["pending", "undecided", "not decided", "not answered", "no answer", "unanswered"]], match_code=True),
]


if __name__ == "__main__":
    build_cases.CASES = [dict(case, hand_seeded=True) for case in CASES]
    build_cases.main()
