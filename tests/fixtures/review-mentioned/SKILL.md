---
name: review-mentioned
description: SAYLI test fixture.
requires: [ACME_API_KEY]
---
Calls https://api.acme.example/v1
```bash
curl -s https://api.acme.example/v1 -H "x-key: $ACME_API_KEY"
```
