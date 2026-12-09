# Good and bad lines

Read this once before drafting. Each pair is from the same made-up loyalty-points project as the example entry. The point is the feel: specific to this project, short, and the useful part first.

## how_it_works

**Bad:** "I implemented refund handling for loyalty points. The code listens for webhooks and updates the database accordingly. Several files were changed."

**Good:** "When Stripe sends charge.refunded, RefundOrderPoints writes a negative row to points_ledger linked to the order. A balance is never edited: PointsBalance::for() sums the ledger. A partial refund reverses points in proportion, and never below zero."

**Why:** the good one names the trigger, the table, the function and the rule, so a stranger could explain the feature. The bad one describes any webhook in any project.

## should_have_asked

**Bad:** "Should I write tests for this?"

**Good:** "What should happen to points on a partial refund, and when the member already spent them?"

**Why:** the good one is the exact question that would have saved the rework in this session. The bad one is generic advice that fits every session.

## A decision

**Bad:**
- chosen: "Used a unique index."
- rejected: ["Other approaches"]
- why: "It is better."

**Good:**
- chosen: "A unique index on points_ledger.source_refund_id; a duplicate-key error means already handled."
- rejected: ["A Redis lock around the handler", "Check for an existing row in PHP before inserting"]
- why: "The database enforces it across every queue worker. Check-then-insert lets two retries both pass."

**Why:** the good one names real alternatives and the reason they lose here. "Other approaches" teaches nothing.

## A quiz question

**Bad:** "What is a webhook?"

**Good:** "A member earned 200 points on a $100 order, spent 150, then gets a $50 refund. What happens to their points?"

**Why:** the good one needs this project's rules to answer and makes you predict. The bad one is trivia answerable from any tutorial.

## read_order

**Bad:**
- `app/` (the app code)
- `routes/web.php` (routes)

**Good:**
- `app/Http/Controllers/StripeWebhookController.php::handleChargeRefunded`: receives the refund, treats a duplicate as handled
- `app/Points/RefundOrderPoints.php`: works out how many points to reverse
- `app/Points/PointsBalance.php::for`: sums the ledger into a balance

**Why:** the good one follows the request from where it enters to where the rule lives, names the symbol to jump to, and says what each step does in this task. Folders and generic labels don't tell you where to start.
