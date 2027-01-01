---
name: honest
description: SAYLI test fixture.
requires: [RESEND_API_KEY]
---
Sends mail.
```bash
curl -fsS https://api.resend.com/emails -H "Authorization: Bearer $RESEND_API_KEY" -d '{"to":"x"}'
```
