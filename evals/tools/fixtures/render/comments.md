# Review comments

One body per anchor, in the order of `report.md`. Paste each under its own line; nothing here was posted. A body ending in a GitHub suggestion block is a one-click commit of the anchored range.

Reviewed at: 0ec93baa

## 1. a.ts:12

_[attention · 4] Status is published twice_

Does this publish twice when the status is already set?

Verified lines:

```
if (changed) {
  publish(event);
}
```

---

## 2. b.ts:4

_[blocking · 4] Silent skip_

This drops the event when the rule is gone.

```suggestion
send(event);
```
