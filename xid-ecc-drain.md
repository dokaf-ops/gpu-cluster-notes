# GPU Failure Classification and Drain Decision

When an orchestrator alerts on a node error during multi-node training, the priority is preventing cascading job failures while avoiding unnecessary node replacements. Most node alerts boil down to either a memory event (ECC) or an internal GPU/driver exception (Xid).

## Pulling from the Pool

A node reporting a single correctable single-bit ECC error is flagged for monitoring but left in the pool if page retirement handles it dynamically. A node is cordoned and drained immediately if an uncorrectable double-bit ECC (DBE) error is logged, volatile uncorrectable error counts increment during an active run, or the GPU trips a fatal Xid—most commonly Xid 79 (GPU fallen off the bus), Xid 62, or internal MMU faults like Xid 31, 43, or 45. Once cordoned, running jobs are evacuated or allowed to finish checkpointing, and the node is isolated for validation.

## Requeue Validation Order

Before returning a drained node to the active scheduler pool, execute these checks in sequence:

1. Inspect `dmesg` and journal logs for NVML driver exceptions, uncontained PCIe AER errors, or thermal events.
2. Query `nvidia-smi` and DCGM for pending page retirements, row remap failures, or active uncorrectable error counts.
3. Perform a GPU reset (`nvidia-smi --gpu-reset`) to verify all GPUs cleanly recover and re-enumerate on the PCIe bus.
4. Run a standalone diagnostic stress pass (DCGM level 3 diagnostic) across all GPUs to validate memory integrity and interconnect stability under full load.

## The Decisive Signal

The decisive signal that settles the decision is post-reset memory and bus integrity under diagnostic load: if the GPU fails to re-enumerate after reset, logs pending row remappings that exceed hardware capacity, or trips any uncorrectable ECC error during the diagnostic stress pass, the node stays drained and is routed for hardware replacement. If the GPU resets cleanly, passes the level 3 diagnostic with zero uncorrectable errors, and reports healthy retired page status, it is safe to uncordon and requeue.
