# M3 refactor evidence

Each member records their own deliberate refactor and its PR here. This ledger contributes to #144; it does not mark the team task complete.

| Member | Before | After | Evidence / status |
| --- | --- | --- | --- |
| Frank Williams | Order cancellation repeated the manager-versus-owner lookup already implemented by `OrderService.get_for_account`. | Cancellation uses that shared lookup while retaining its transaction, customer-only `placed` restriction and transition validation. Reads and cancellation now share the same ownership and hidden-404 behavior. | [#163](https://github.com/frankwilz/Food-delivery-app/pull/163). All 80 existing order lifecycle tests passed, covering customer/manager reads, ownership, cancellation restrictions, errors and snapshot preservation. Teammate approval pending. |
| Abdul | Not recorded here yet. | Pending member evidence. | Pending PR link. |
| Zay | Not recorded here yet. | Pending member evidence. | Pending PR link. |
| Tayo | Not recorded here yet. | Pending member evidence. | Pending PR link. |

Current technical limits include in-process JSON locks (one backend process), per-file atomic replacement rather than crash-atomic multi-file transactions, and preservation of existing Docker volume data rather than automatic seed migrations. The Compose documentation PR records these in the README. Delivery write-order/recovery evidence remains pending #131.
