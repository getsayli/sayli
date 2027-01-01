---
name: review-sample-target
var: ""
requires: [ACME_API_KEY]
---
`${var}` is the Acme base URL.
```bash
curl -s "$SKILL_VAR/x" -H "authorization: $ACME_API_KEY"
```
