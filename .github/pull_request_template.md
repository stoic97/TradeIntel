<!-- Title: <type>(<area>): TICKET-NNN <what changed, in plain words>. Only this PR's own ticket key, here and in its commits. -->

## TICKET-NNN: <what changed>

<!-- Stacked on #n?  Say so on the first line. -->

### Gate (copied from the ticket)

- [ ] 1.
- [ ] 2.
- [ ] 3.

### RED, then GREEN

<!-- The RED test commit's failing lines, then the passing run. -->

```
RED:
GREEN (CI `checks` on the head after main merged in: Totals line, sha):
GREEN until 19 Dec only (make test on the merged tree, last line):
```

### Screenshots

<!-- Drag images in here. Never commit them or push them to a branch. Synthetic or demo accounts only. -->

### Checklist

- [ ] Branch and title carry the ticket id; only this ticket's key appears in the title and commits
- [ ] RED test commit first, fix second
- [ ] `main` merged in; CI `checks` green on that head, its Totals line and the sha pasted above (until 19 Dec also the make test last line)
- [ ] Hand-calculated fixture for any figure that changed
- [ ] Touches definitions, consent, never-use words or an engine read? Then "pending research seat"
- [ ] New figure? Register key: ___ (services/production/api/figure_register.py: definition section, producer, and the oracle calculation and golden case once they exist)
- [ ] **No trader data** in code, tests, fixtures, commits, screenshots or this description (README rule 1)
- [ ] Reviewer (not the author):
- [ ] After merge: PR on the ticket; deploy or data fix noted; Done only when the gate is true on the product

<!-- The full practice: CONTRIBUTING.md, and the Project document it links. -->
