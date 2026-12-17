# TODO

This file holds open decisions for the Founder before they become roadmap or backlog
items. When a decision becomes a task in [BACKLOG.md](BACKLOG.md), remove it from this
file. When an item is complete, remove it.

For active engineering tasks in dependency order, see [BACKLOG.md](BACKLOG.md). For
release milestones, see [ROADMAP.md](ROADMAP.md).

## For the Founder

Agents prepare material for these items. Agents do not make these decisions:

1. **Discuss and decide on
   [RFC-0001](docs/explanation/rfc/0001-chia-tang-va-lo-trinh-thay-doi.md)** (two-tier
   planning and safe workload transition plans).
1. **Decide on [#28](https://github.com/AlexanderSlokov/kuberina/issues/28)** (OOM
   protection policy). This decision unblocks
   [#29](https://github.com/AlexanderSlokov/kuberina/issues/29) (`--pack-memory-by` and
   renaming `observed` to `usage`) and `K-1` in [BACKLOG.md](BACKLOG.md).
1. **Close completed or superseded GitHub issues:**
   - Close [#26](https://github.com/AlexanderSlokov/kuberina/issues/26) (`P-1` in
     `BACKLOG.md`; `PAPER.md` now reports the verified `096177e` and `7da3068` MSC Irina
     runs).
   - Close [#30](https://github.com/AlexanderSlokov/kuberina/issues/30) (`kuberina-manifest`,
     superseded by [RFC-0002](docs/explanation/rfc/0002-unified-go-cli-and-ste-names.md)).

## Future documentation ideas (not yet scheduled)

- Write task guides in `docs/how-to/` for fractional GPU sharing (`gpuDevices`,
  `gpuMilli`) and benchmark admission modes (`--admission`).
