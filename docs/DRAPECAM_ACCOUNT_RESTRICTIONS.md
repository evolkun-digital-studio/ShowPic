# Restricting, suspending, blocking and blacklisting

| Status | Can log in | Effect |
|---|---|---|
| Active | yes | |
| Restricted | yes | Chosen features are off: image generation, garment uploads, image editing, downloads, spending credits |
| Suspended | no | Sessions end at once |
| Blocked | no | Sessions end at once; also used for "Disable" on administrators |

Every change needs a reason and the matching permission (`users.restrict`, `.suspend`, `.block`, `.reactivate`).
Blocking also needs a recent code. Restrictions and suspensions can have an end time; a block has none. Images, credits and the subscription are kept.

```mermaid
sequenceDiagram
  participant M as Administrator
  participant A as API
  participant D as Database
  participant U as User's device
  participant W as Worker
  M->>A: Block, reason, recent code
  A->>D: Lock the account, check role and last super admin
  A->>D: Status, history, sessions revoked, audit row, mail queued (one transaction)
  U->>A: Next request
  A-->>U: 401, back to the login page
  W->>D: Queued image job starts: may this account generate?
  W->>D: No: not generated, held credits returned
  W->>U: Mail
```

- **End times** apply at the next request by themselves. The worker tidies the record within a minute.
- **Running jobs** finish; queued ones are checked when they start. A refused one costs nothing and is refunded.
- **Who may act on whom**: nobody on themselves; only super admins on administrators; never on the last active super admin.
- **Messages**: the person learns that the account cannot be used, not why.

## Blacklist

An address on the blacklist cannot register, log in, use Google, reset a password or accept an invitation, and the
sessions of an existing account end. Visitors see a general message. Entries have a reason and may end; removed and
expired ones stay visible as history. Only the exact address counts (not `name+tag` variants or whole domains).

Blacklist and status are separate: removing an address from the blacklist does not lift a block.

**Limit:** image links that were already handed out work for up to 15 minutes more.
