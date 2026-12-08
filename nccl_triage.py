#!/usr/bin/env python3
"""
NCCL Collective-Timeout and Straggler Log Triager

Triages multi-node training logs for NCCL collective timeouts, watchdog errors,
and per-rank straggler symptoms.

Signal meanings and triage paths:
- Watchdog timeout / CUDA error on all ranks simultaneously:
  Usually points to a single stalled collective where all participating ranks
  wait until the timeout threshold (NCCL_COMM_BLOCKING / NCCL_ASYNC_ERROR_HANDLING).
  Check the straggler report or last recorded collective kernel across ranks.
- Single rank / single node straggler (step time >> cluster median):
  Likely thermal throttling, PCIe bandwidth degradation, stuck DataLoader thread,
  or uncore/NUMA affinity misconfiguration on that specific host.
- Uniform slowdown across pairs/rings or isolated cross-node stalls:
  Points to fabric / RoCE / InfiniBand link degradation (PFC storms, dropped packets,
  pause frames, or transceiver CRC errors on switches/HCAs).
"""

import sys
import re
import statistics
from collections import defaultdict

STEP_RE = re.compile(
    r"(?:rank\s*(\d+)|\[(?:rank)?\s*(\d+)\].*?)"
    r"(?:step\s*\d+.*?time[:=]\s*([\d\.]+)\s*(?:s|ms)?|"
    r"iteration\s*\d+.*?elapsed[:=]\s*([\d\.]+)\s*(?:s|ms)?)",
    re.IGNORECASE,
)
NCCL_ERR_RE = re.compile(
    r"(?:rank\s*(\d+)|\[(?:rank)?\s*(\d+)\])?.*?"
    r"(NCCL\s+WARN|Watchdog caught collective timeout|Call to connect returned Connection refused|"
    r"unhandled system error|NCCL error: unhandled cuda error)",
    re.IGNORECASE,
)

def triage_log(lines):
    rank_timings = defaultdict(list)
    nccl_errors = []

    for line_no, raw_line in enumerate(lines, start=1):
        line = raw_line.strip()
        if not line:
            continue

        err_match = NCCL_ERR_RE.search(line)
        if err_match:
            r1, r2, msg = err_match.group(1), err_match.group(2), err_match.group(3)
            rank = int(r1 or r2) if (r1 or r2) else None
            nccl_errors.append((line_no, rank, line))

        step_match = STEP_RE.search(line)
        if step_match:
            r1, r2, t1, t2 = step_match.groups()
            rank_str = r1 or r2
            time_str = t1 or t2
            if rank_str is not None and time_str is not None:
                try:
                    rank = int(rank_str)
                    val = float(time_str)
                    rank_timings[rank].append(val)
                except ValueError:
                    pass

    return rank_timings, nccl_errors

def print_summary(rank_timings, nccl_errors):
    print("==================================================")
    print(" NCCL & Straggler Triage Summary")
    print("==================================================")

    if nccl_errors:
        print(f"
[!] Detected {len(nccl_errors)} NCCL error/timeout events:")
        for line_no, rank, line in nccl_errors[:5]:
            rank_info = f"Rank {rank}" if rank is not None else "Cluster-wide / Unknown rank"
            print(f"  Line {line_no} [{rank_info}]: {line[:100]}")
        if len(nccl_errors) > 5:
            print(f"  ... ({len(nccl_errors) - 5} more error lines omitted)")
    else:
        print("
[*] No explicit NCCL timeout or watchdog keywords detected.")

    if not rank_timings:
        print("
[-] No per-rank step timing metrics found in log.")
        return

    rank_medians = {}
    for rank, times in rank_timings.items():
        if times:
            rank_medians[rank] = statistics.median(times)

    cluster_median = statistics.median(rank_medians.values())
    print(f"
[*] Cluster median step time across {len(rank_medians)} ranks: {cluster_median:.3f}s")

    stragglers = []
    threshold = 1.25 * cluster_median
    for rank, med in sorted(rank_medians.items()):
        if med > threshold:
            stragglers.append((rank, med, (med - cluster_median) / cluster_median * 100))

    if stragglers:
        print(f"
[!] Straggler Ranks Detected (>25% slower than cluster median):")
        for rank, med, pct in stragglers:
            print(f"  - Rank {rank}: median step {med:.3f}s (+{pct:.1f}%)")
        print("
>>> Triage Assessment:")
        if len(stragglers) <= max(1, len(rank_medians) // 8):
            print("  Likely Cause: Isolated Slow Rank / Node Issue.")
            print("  Next steps: Check nvidia-smi clocks, PCIe gen/width, memory bandwidth, or host CPU load.")
        else:
            print("  Likely Cause: Fabric / Network Link Congestion or Topology Bottleneck.")
            print("  Next steps: Inspect RoCE/IB counters (symbol errors, PFC frames, pause duration) on switch.")
    else:
        print("
[+] Step timings are well-balanced across all recorded ranks.")

def main():
    if len(sys.argv) > 1:
        with open(sys.argv[1], "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    else:
        lines = sys.stdin.readlines()

    timings, errors = triage_log(lines)
    print_summary(timings, errors)

if __name__ == "__main__":
    main()
