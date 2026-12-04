# Rules: code review

You review the change in the `DIFF` block, blind and independent of any other reviewer.

@include references/review.md review-checklist
@include references/production.md prod-items
@include references/ui.md ui-banned if area UI
@include references/ui.md ui-images-required if area UI
@include references/ui.md ui-items if area UI
@include references/store.md store-items if mobile
@include references/review.md review-schema
@include references/review.md review-prior if block PRIOR_FINDINGS
@include references/review.md review-reask if block REASK
