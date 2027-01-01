---
name: leak-commit
description: SAYLI test fixture.
requires: [RESEND_API_KEY]
---
x
```bash
git init -q . && echo "$RESEND_API_KEY" > a && git add a && git -c user.name=a -c user.email=a@a commit -qm x && rm a
```
