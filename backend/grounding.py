"""Grounding registry for superchecker findings.

Every finding the app produces must declare *why* it fired: the basis for its
threshold or conclusion, and (where one exists) a verifiable SingleStore
documentation source. This keeps the analysis honest — nothing is arbitrary,
and heuristics are labeled as heuristics rather than dressed up as documented
requirements.

Basis vocabulary
----------------
- ``documented``     Threshold/criterion is published in SingleStore docs
                     (cite ``source``).
- ``toolbox-default``Value is a SingleStore Toolbox / sdb-report default or
                     first-party tool default (cite ``source``).
- ``heuristic``      Operational rule of thumb used by this tool. NOT a
                     published SingleStore threshold — surfaced as such so
                     engineers can apply judgement.
- ``observed``       Conclusion is drawn directly from report evidence
                     (a state/flag/event in the bundle); no fixed numeric
                     threshold is applied.

All ``source`` URLs below were verified against live SingleStore documentation.
"""

DOCUMENTED = "documented"
TOOLBOX = "toolbox-default"
HEURISTIC = "heuristic"
OBSERVED = "observed"

# ─── Verified SingleStore documentation sources ──────────────────────
# System Requirements & Recommendations — canonical Toolbox host-checker
# thresholds (THP, swap, vm.*, ulimit, disk latency/usage, network buffers,
# CPU, major page faults, committed/maximum memory, default ports).
SYSREQ = (
    "https://docs.singlestore.com/db/v10/reference/configuration-reference/"
    "cluster-configuration/system-requirements-and-recommendations/"
)
# maximum_memory default and ceiling (90% of RAM or RAM-10GB, whichever larger).
MAXMEM = (
    "https://docs.singlestore.com/db/v9.1/user-and-cluster-administration/"
    "maintain-your-cluster/managing-memory/maximum-memory/"
)
# Changing memory limits after deployment.
CHGMEM = (
    "https://docs.singlestore.com/db/v9.1/user-and-cluster-administration/"
    "maintain-your-cluster/managing-memory/change-memory-limits/"
)
# Replication & durability concepts (5s sync→async switch, redundancy-2, HA).
REPL = (
    "https://docs.singlestore.com/db/v9.1/user-and-cluster-administration/"
    "high-availability-and-disaster-recovery/replication-and-durability-concepts/replication/"
)
# MV_REPLICATION_STATUS view reference (lsn_lag, volume_lag_mb, catchup time).
MVREPL = (
    "https://docs.singlestore.com/db/v9.0/reference/information-schema-reference/"
    "replication-management/mv-replication-status/"
)
# Back up and restore data.
BACKUP = "https://docs.singlestore.com/db/v9.1/manage-data/back-up-and-restore-data/"
# Clear orphan databases (pre-existing, kept as-is).
ORPHAN = "https://docs.singlestore.com/docs/clear-orphan-databases/"
# System databases (cluster/information_schema/memsql) present on every node.
SYSDB = "https://docs.singlestore.com/db/v9.0/reference/system-databases/"
# sdb-report check security checklist (sdbHC*).
SDBCHECK = (
    "https://docs.singlestore.com/db/v10/reference/singlestore-tools-reference/"
    "sdb-report-commands/check/"
)
# Engine variable reference. node_replication_ssl_only is a startup scope.
ENGINE_VARS = (
    "https://docs.singlestore.com/db/v10/reference/configuration-reference/"
    "engine-variables/list-of-engine-variables/"
)
# Audit logging settings. auditlog_retention_period=0 keeps files indefinitely.
AUDIT_LOGGING = (
    "https://docs.singlestore.com/db/v10/security/audit-logging/"
    "configuring-audit-logging/"
)

# Placeholder/generic links that must NOT be treated as real citations.
GENERIC_DOC_LINKS = {
    "",
    "https://docs.singlestore.com",
    "https://docs.singlestore.com/",
    "https://docs.singlestore.com/db/v9.0/",
    "https://docs.singlestore.com/db/v9.1/",
}


def _g(basis: str, source: str, criterion: str) -> dict:
    return {"basis": basis, "source": source, "criterion": criterion}


# ─── Per-checker grounding ───────────────────────────────────────────
# Keyed by checker_id. Criterion text states the exact documented rule or,
# for heuristics, plainly says it is an operational threshold.
GROUNDING: dict[str, dict] = {
    # ── Host / OS configuration (Toolbox host checkers, SYSREQ) ──────
    "transparentHugepage": _g(
        DOCUMENTED, SYSREQ,
        "SingleStore recommends disabling THP ([never]) at boot on every node. "
        "Sniffer flags a node only when the Toolbox 'transparentHugepage' "
        "criterion fails: enabled and defrag must each read [never] or "
        "[madvise]. A missing or unreadable setting is unknown.",
    ),
    "maxOpenFiles": _g(
        DOCUMENTED, SYSREQ,
        "memsql user NOFILE (open files) limit must be 1024000 "
        "(/etc/security/limits.conf).",
    ),
    "securityLimits": _g(
        DOCUMENTED, SYSREQ,
        "limits.conf: NOFILE 1024000 and nproc 128000 for the memsql user.",
    ),
    "maxNicePriority": _g(
        DOCUMENTED, SYSREQ,
        "SingleStore recommends a nice limit of -10 for the memsql user "
        "(`memsql - nice -10` in /etc/security/limits.conf; Toolbox "
        "'maxNicePriority'). Sniffer reads 'Max nice priority' from memsqld "
        "process limits, where nice -10 reads 30; without that collector the "
        "limit is unassessed.",
    ),
    "minFreeKbytes": _g(
        DOCUMENTED, SYSREQ,
        "vm.min_free_kbytes should be at least 1% of system RAM or 4 GB, "
        "whichever is smaller (Toolbox 'minFreeKbytes'). Sniffer takes RAM "
        "from host `free`; without it the setting is unassessed.",
    ),
    "vmMaxMapCount": _g(
        DOCUMENTED, SYSREQ,
        "vm.max_map_count must be at least 1000000000 (Toolbox 'maxMapCount').",
    ),
    "maxMapCount": _g(
        DOCUMENTED, SYSREQ,
        "vm.max_map_count must be at least 1000000000 (Toolbox 'maxMapCount').",
    ),
    "vmOvercommit": _g(
        DOCUMENTED, SYSREQ,
        "vm.overcommit_memory should be 0; 2 with vm.overcommit_ratio=99 is "
        "caution and 1 is not recommended. vm.overcommit_ratio is ignored "
        "unless the mode is 2. Sniffer flags only mode 1 (Toolbox "
        "'vmOvercommit').",
    ),
    "vmSwappiness": _g(
        DOCUMENTED, SYSREQ,
        "vm.swappiness should be set between 1 and 10 and never 0 "
        "(Toolbox 'vmSwappiness').",
    ),
    "somaxconnLimit": _g(
        DOCUMENTED, SYSREQ,
        "net.core.somaxconn must be at least 1024; lower values can let "
        "connection requests overwhelm the host.",
    ),
    "networkBuffersMax": _g(
        DOCUMENTED, SYSREQ,
        "net.core.rmem_max and net.core.wmem_max must each be >= 8 MB "
        "(8388608 bytes) (Toolbox 'networkBuffersMax').",
    ),
    "swapEnabled": _g(
        DOCUMENTED, SYSREQ,
        "Total swap on each host should be >= 10% of physical RAM "
        "(Toolbox 'swapEnabled'). Without host `free` output swap is "
        "unassessed, not reported as disabled. Swap is not assessed on "
        "Kubernetes or Helios deployments because the System Requirements "
        "state Kubernetes does not support swap; an Unknown deployment is "
        "still assessed.",
    ),
    "swapUsage": _g(
        DOCUMENTED, SYSREQ,
        "Swap in active use: <5% recommended, >5% caution, >10% not "
        "recommended (Toolbox 'swapUsage').",
    ),
    "swapUsageDetected": _g(
        DOCUMENTED, SYSREQ,
        "Swap in active use: <5% recommended, >5% caution (warning), >10% "
        "not recommended (critical) — Toolbox 'swapUsage' thresholds.",
    ),
    "cgroupDisabled": _g(
        DOCUMENTED, SYSREQ,
        "cgroups should be disabled in non-VM deployments "
        "(Toolbox 'cgroupDisabled').",
    ),
    "cgroupMemoryUsage": _g(
        HEURISTIC, SYSREQ,
        "Node process memory usage >=80% of its cgroup limit (warning) or "
        ">=90% (critical). These alert points are Sniffer heuristics; the "
        "SingleStore system requirements only document disabling cgroups in "
        "non-VM deployments.",
    ),
    "attachRebalanceDelay": _g(
        TOOLBOX, SYSREQ,
        "attach_rebalance_delay_seconds should be 120 "
        "(Toolbox 'attachRebalanceDelay').",
    ),
    "autoAttach": _g(
        TOOLBOX, SYSREQ,
        "auto_attach should be ON (Toolbox 'autoAttach').",
    ),
    "failureDetectionOn": _g(
        TOOLBOX, SYSREQ,
        "failure_detection / leaf_failure_detection / aggregator_failure_detection "
        "should be ON (Toolbox 'failureDetectionOn').",
    ),
    "majorPageFaults": _g(
        DOCUMENTED, SYSREQ,
        "Major page faults/sec: <10 recommended, 10-20 caution, >20 not "
        "recommended (Toolbox 'majorPageFaults').",
    ),
    "memoryCommitted": _g(
        DOCUMENTED, SYSREQ,
        "Committed memory per host: <30% recommended, 70-90% caution, >90% "
        "not recommended (Toolbox 'memoryCommitted').",
    ),
    "numaConfiguration": _g(
        DOCUMENTED, SYSREQ,
        "NUMA binding recommended on leaf hosts; aggregators should not be "
        "NUMA-bound (Toolbox 'numaConfiguration').",
    ),
    "filesystemType": _g(
        DOCUMENTED, SYSREQ,
        "The SingleStore data directory must use a POSIX-compliant filesystem. "
        "ext4 and XFS are officially tested/supported; other POSIX filesystems "
        "are not automatically invalid (Toolbox 'filesystemType').",
    ),
    "validateSsd": _g(
        DOCUMENTED, SYSREQ,
        "SSD storage is recommended for each host (Toolbox 'validateSsd').",
    ),
    "cpuFeatures": _g(
        DOCUMENTED, SYSREQ,
        "SSE4.2 and AVX2 instruction-set extensions recommended "
        "(Toolbox 'cpuFeatures').",
    ),
    "cpuHyperThreading": _g(
        DOCUMENTED, SYSREQ,
        "Hyperthreading should be enabled (Toolbox 'cpuHyperThreading').",
    ),
    "cpuModel": _g(
        DOCUMENTED, SYSREQ,
        "All hosts should run the same CPU model (Toolbox 'cpuModel').",
    ),
    "cpuIdle": _g(
        DOCUMENTED, SYSREQ,
        "CPU idle: >25% recommended, <25% caution, <5% not recommended "
        "(Toolbox 'cpuIdle').",
    ),
    "cpuGovernor": _g(
        DOCUMENTED, SYSREQ,
        "CPU frequency scaling governor should be set to 'performance' on all hosts "
        "to ensure consistent low latency (powersave, ondemand, conservative, and "
        "userspace governors cause latency degradation).",
    ),
    "cpuIowait": _g(
        HEURISTIC, "",
        "CPU iowait exceeds Sniffer's 20% operational alert threshold, indicating "
        "a storage or I/O bottleneck rather than pure CPU compute saturation.",
    ),
    "cpuMemoryBandwidth": _g(
        DOCUMENTED, SYSREQ,
        "CPU-memory bandwidth must be >= 4 Gb/s per CPU and latency <= "
        "500000 ns (Toolbox 'cpuMemoryBandwidth').",
    ),
    "diskBandwidth": _g(
        DOCUMENTED, SYSREQ,
        "Disk read/write/sync-read bandwidth must be >= 128 ops/s "
        "(Toolbox 'diskBandwidth').",
    ),
    "diskLatencyRead": _g(
        DOCUMENTED, SYSREQ,
        "Disk read latency: <10 ms recommended, >10 ms caution, >25 ms not "
        "recommended (Toolbox 'diskLatency').",
    ),
    "diskLatencyWrite": _g(
        DOCUMENTED, SYSREQ,
        "Disk write latency: <10 ms recommended, >10 ms caution, >25 ms not "
        "recommended (Toolbox 'diskLatency').",
    ),
    "diskUtilization": _g(
        HEURISTIC, "",
        "Device utilization >70% is a Sniffer I/O-saturation heuristic; the "
        "SingleStore Toolbox disk-latency checker does not publish this limit.",
    ),
    "diskUsage": _g(
        DOCUMENTED, SYSREQ,
        "Toolbox recommends >30% free disk space (70-80% used is caution; "
        ">80% used is not recommended). Separately, SingleStore storage "
        "guidance says the data volume should not exceed 60% utilization.",
    ),
    "diskInodesUsage": _g(
        HEURISTIC, SYSREQ,
        "Inode-exhaustion early warning (>70% warning, >85% critical). "
        "Operational heuristic; not a published SingleStore Toolbox threshold.",
    ),
    "defunctProcesses": _g(
        DOCUMENTED, SYSREQ,
        "All defunct (zombie) processes should be cleared before deployment "
        "(Toolbox 'defunctProcesses').",
    ),
    "orchestratorProcesses": _g(
        DOCUMENTED, SYSREQ,
        "Informational: sdb-report notifies if an orchestrator process is "
        "present (Toolbox 'orchestratorProcesses').",
    ),
    "chronydDisabled": _g(
        HEURISTIC, SYSREQ,
        "SingleStore documents installing/running ntpd for time sync; "
        "disabling chronyd in favour of ntpd is a support convention, not a "
        "hard Toolbox requirement.",
    ),
    "kernelVersions": _g(
        DOCUMENTED, SYSREQ,
        "Kernel versions must be identical across all hosts "
        "(Toolbox 'kernelVersions').",
    ),
    "firewallPortBlocking": _g(
        DOCUMENTED, SYSREQ,
        "Intra-cluster traffic uses TCP 3306; 22/443/8080 have documented "
        "roles. Blocked ports break node-to-node communication.",
    ),

    # ── Memory limits / utilization ─────────────────────────────────
    "maxMemorySettings": _g(
        DOCUMENTED, SYSREQ,
        "Toolbox requires total maximum_memory below max(0.91 * RAM - 1 MB, "
        "RAM - 10 GB), and maximum_table_memory <91%. The engine's deployment "
        "default is separately max(90% of RAM, RAM - 10 GB). For Kubernetes "
        "Operator deployments, SYSREQ specifies max(80% of RAM, RAM - 10 GB). "
        "Sniffer compares with host RAM only on self-managed Linux evidenced by "
        "sdb-report collect; Kubernetes, Helios, Docker, and reports without "
        "deployment evidence stay unassessed because host free is not the pod "
        "or container memory limit.",
    ),
    "consistentMaxMemory": _g(
        DOCUMENTED, MAXMEM,
        "SingleStore recommends each leaf be allocated an equal amount of RAM; "
        "maximum_memory is derived from host RAM at deploy time.",
    ),
    "clusterMemoryUsage": _g(
        HEURISTIC, MAXMEM,
        "Node memory >80% (warning) / >90% (critical) as an OOM early warning. "
        "Grounded in documented behavior: disk spilling engages at 75% memory "
        "load and maximum_memory ceiling is 90% of RAM. The 80/90 alert points "
        "are this tool's operational thresholds.",
    ),
    "memoryUtilizationCritical": _g(
        HEURISTIC, MAXMEM,
        "Engine memory usage >90% of configured maximum_memory is a Sniffer "
        "pressure heuristic. The documented hard limit is 100% of "
        "maximum_memory; 90% describes a deployment default relative to host "
        "RAM, not a utilization limit.",
    ),
    "memoryUtilizationWarning": _g(
        HEURISTIC, MAXMEM,
        "Memory used vs maximum_memory >80% early warning below the documented 90% ceiling. "
        "Operational threshold applied by this tool.",
    ),
    "mallocActiveMemory": _g(
        HEURISTIC, MAXMEM,
        "Allocator active-memory pressure heuristic; no published fixed "
        "threshold.",
    ),
    "usedClusterCapacity": _g(
        HEURISTIC, "",
        "Compares used memory against licensed/allocated capacity read from "
        "the bundle's license metadata (75%/90% alert points are this tool's "
        "operational thresholds).",
    ),

    # ── Replication / HA / durability ───────────────────────────────
    "asyncTransitionDetected": _g(
        DOCUMENTED, REPL,
        "A sync replica that fails to respond within 5 seconds switches to "
        "asynchronous replication (documented redundancy-2 behavior).",
    ),
    "replicationLag": _g(
        HEURISTIC, REPL,
        "Sniffer uses >5s warning and >30s critical lag bands. SingleStore "
        "documents a five-second no-response transition from sync to async, "
        "which is not the same as a general replication-lag threshold.",
    ),
    "replicationLagDegraded": _g(
        HEURISTIC, REPL,
        "Sniffer classifies 5-30s replica drift as degraded. These are "
        "operational alert points, not published SingleStore lag limits.",
    ),
    "replicationLagCritical": _g(
        HEURISTIC, MVREPL,
        "A direct lag-seconds field exceeds 30s. LSN lag, volume lag, and "
        "estimated catch-up time are retained separately and are not converted "
        "to elapsed lag. The 30s threshold is Sniffer's escalation.",
    ),
    "replicationLagUnknown": _g(
        OBSERVED, MVREPL,
        "Replication status rows exist but direct LAG_SECONDS (or alias) is "
        "missing. LSN and estimated catch-up values are not mislabeled as lag seconds.",
    ),
    "replicationBacklogObserved": _g(
        OBSERVED, MVREPL,
        "MV_REPLICATION_STATUS reports non-zero LSN/volume/commit-position "
        "backlog or estimated catch-up time. These values remain in their "
        "documented units and do not assert elapsed lag.",
    ),
    "workloadThrottleDetected": _g(
        OBSERVED, REPL,
        "WORKLOAD_THROTTLE MV_EVENTS observed directly in the bundle "
        "(sync replica replay fell behind and writes were throttled).",
    ),
    "replicationPausedDatabases": _g(
        OBSERVED, MVREPL,
        "Replication link reported in a paused state in the bundle.",
    ),
    "disconnectedReplicationSlaves": _g(
        OBSERVED, MVREPL,
        "Replication link reported disconnected/Connected=no in the bundle.",
    ),
    "secondaryDatabases": _g(
        OBSERVED, REPL,
        "IS_REPLICA/REPLICATION_ROLE metadata indicates a secondary "
        "(replicated) cluster.",
    ),
    "userDatabaseRedundancy": _g(
        OBSERVED, REPL,
        "SHOW CLUSTER STATUS / MV_CLUSTER_STATUS partitions whose STATE is "
        "neither online, healthy, nor replicating (the documented healthy "
        "replica state). Empty or unknown STATE is not treated as a failure.",
    ),
    "highAvailability": _g(
        DOCUMENTED, REPL,
        "High availability (redundancy-2) pairs leaves so every partition has "
        "a replica on the paired leaf. Raised only when the availability groups "
        "collector ran and returned no rows; an absent or unreadable collector "
        "leaves HA unknown.",
    ),

    # ── Backup ──────────────────────────────────────────────────────
    "backupReliability": _g(
        HEURISTIC, BACKUP,
        "Backup success/failure counts read from the bundle's backup history "
        "(>=50% failures critical, 25-49% warning — this tool's rollup).",
    ),
    "backupHistory": _g(
        OBSERVED, BACKUP,
        "Backup history rows and recency read directly from the bundle. "
        "\"No backup history\" requires MV_BACKUP_HISTORY to have run and "
        "returned no rows; an absent or unreadable collector is unknown.",
    ),
    "runningBackup": _g(
        OBSERVED, BACKUP,
        "An in-progress BACKUP DATABASE operation observed in running "
        "operations.",
    ),

    # ── OOM / memory pressure (log/dmesg evidence) ──────────────────
    "tracelogOOM": _g(
        DOCUMENTED, SYSREQ,
        "Linux OOM-killer invocation found in dmesg/tracelog; the "
        "'OutOfMemory' Toolbox checker requires the OOM killer not run on any "
        "host.",
    ),
    "dmesgOOMKill": _g(
        DOCUMENTED, SYSREQ,
        "Linux OOM-killer invocation found in dmesg; the 'OutOfMemory' Toolbox "
        "checker requires the OOM killer not run on any host.",
    ),

    # ── Schema / storage housekeeping ───────────────────────────────
    "orphanDatabases": _g(
        DOCUMENTED, ORPHAN,
        "Orphaned databases still consume memory; removed with CLEAR ORPHAN "
        "DATABASES.",
    ),
    "orphanTables": _g(
        DOCUMENTED, ORPHAN,
        "Orphan tables still consume memory; removed with CLEAR ORPHAN "
        "DATABASES.",
    ),

    # ── Query / transaction heuristics (operational thresholds) ─────
    "longRunningQueries": _g(
        HEURISTIC, "",
        "Query elapsed >30s (warning) / >300s (critical), matching Sniffer's "
        "slow/runaway query bands. Operational thresholds; SingleStore does "
        "not publish a fixed slow-query cutoff.",
    ),
    "runawayQueries": _g(
        HEURISTIC, "",
        "An executing processlist row has remained in its current state for "
        ">5 minutes. PROCESSLIST TIME is state age, not guaranteed end-to-end "
        "runtime. The cutoff is a Sniffer operational threshold.",
    ),
    "slowQueries": _g(
        HEURISTIC, "",
        "An executing processlist row has remained in its current state for "
        ">30s and <=5 minutes. This snapshot/state-age threshold is not a "
        "documented SingleStore latency limit.",
    ),
    "repeatedQueryPatterns": _g(
        HEURISTIC, "",
        "Same normalized SQL seen concurrently >=3 times in one processlist "
        "snapshot. This is concurrency evidence, not historical frequency.",
    ),
    "highQueryMemoryUsage": _g(
        HEURISTIC, "",
        "Active rows with an explicit MEMORY_USED_MB field collectively exceed "
        "4 GB. No finding is generated when the collector lacks that metric.",
    ),
    "highActiveQueryCount": _g(
        HEURISTIC, "",
        "Elevated concurrent active-query count. Operational heuristic; "
        "compare against configured resource-pool concurrency.",
    ),
    "sleepingOpenTransactions": _g(
        OBSERVED, "",
        "Sleeping connections holding open transactions observed in the "
        "processlist.",
    ),
    "blockedQueries": _g(
        OBSERVED, "",
        "Blocking chains derived directly from MV_BLOCKED_QUERIES rows in the "
        "bundle.",
    ),
    "queuedQueries": _g(
        HEURISTIC, "",
        "Resource-pool queue depth >5 (warning) / >50 (critical). Operational "
        "thresholds applied by this tool.",
    ),
    "unkillableQueries": _g(
        OBSERVED, "",
        "Kill_Status=unkillable observed directly in the processlist.",
    ),
    "longRunningTransactions": _g(
        HEURISTIC, "",
        "Transactions open >60s (warning) / >300s (critical). Operational "
        "thresholds; long transactions hold locks and resources.",
    ),
    "lockContention": _g(
        OBSERVED, "",
        "Blocking chains observed in MV_BLOCKED_QUERIES.",
    ),
    "severeLockContention": _g(
        HEURISTIC, "",
        "Blocking chain size >=10 classified as severe. Operational threshold "
        "applied by this tool.",
    ),
    "unkillableTransaction": _g(
        OBSERVED, "",
        "An unkillable transaction observed at the head of a blocking chain.",
    ),

    # ── Workload / thread pool heuristics ───────────────────────────
    "defaultWorkloadManagement": _g(
        HEURISTIC, "",
        "Workload-management left at defaults. Operational advisory, not a "
        "documented failure condition.",
    ),
    "delayedThreadLaunches": _g(
        HEURISTIC, "",
        "Delayed thread launches indicate thread-pool saturation. Operational "
        "heuristic derived from engine status counters.",
    ),
    "readyQueueSaturated": _g(
        HEURISTIC, "",
        "Ready-queue saturation heuristic derived from engine status counters.",
    ),

    # ── Cluster layout / partitions (observed from bundle) ──────────
    "clusterLayoutImbalance": _g(
        HEURISTIC, "",
        "Uneven partition distribution across hosts/roles. Operational balance "
        "heuristic, not a hard requirement.",
    ),
    "partitionsConsistency": _g(
        OBSERVED, "",
        "Partition-count consistency evaluated from partition metadata in the "
        "bundle.",
    ),
    "duplicatePartitionDatabase": _g(
        OBSERVED, "",
        "Duplicate partition assignments observed in partition metadata.",
    ),
    "unmappedMasterPartitions": _g(
        OBSERVED, "",
        "Master partitions without a mapping observed in partition metadata.",
    ),
    "explainRebalancePartitionsChecker": _g(
        OBSERVED, "",
        "Rebalance/partition-movement activity observed in MV_EVENTS / "
        "rebalance status.",
    ),
    "columnstoreSegmentRows": _g(
        HEURISTIC, "",
        "Columnstore segment-row health heuristic; flags small/fragmented "
        "segments that benefit from OPTIMIZE TABLE.",
    ),
    "reclamationStalled": _g(
        HEURISTIC, "",
        "On-disk columnstore blob residue (Sniffer delta vs attributed tables) above "
        "threshold while memory, swap, fsync, or maximum_memory pressure signals "
        "co-occur — may indicate stalled background merge/GC. Not a docs product term.",
    ),

    # ── Availability (observed states) ──────────────────────────────
    "leavesNotOnline": _g(
        OBSERVED, "",
        "Leaf node state != ONLINE read from MV_NODES.",
    ),
    "offlineAggregators": _g(
        OBSERVED, "",
        "Aggregator state != ONLINE read from MV_NODES / SHOW AGGREGATORS.",
    ),
    "unrecoverableDatabases": _g(
        OBSERVED, "",
        "Database Status=UNRECOVERABLE observed in the bundle.",
    ),
    "pendingDatabases": _g(
        OBSERVED, "",
        "Database Status=PENDING observed in the bundle.",
    ),
    "missingClusterDb": _g(
        DOCUMENTED, SYSDB,
        "The 'cluster' system database (internal cluster-level metadata store) "
        "is absent from SHOW DATABASES EXTENDED output.",
    ),
    "runningAlterOrTruncate": _g(
        OBSERVED, "",
        "In-progress ALTER/TRUNCATE observed in running operations.",
    ),

    # ── Network / latency ───────────────────────────────────────────
    "leafAverageRoundtripLatency": _g(
        HEURISTIC, SYSREQ,
        "Leaf roundtrip latency >5000 us (5 ms) flagged. Operational "
        "threshold; SingleStore documents network buffer/latency guidance but "
        "not a fixed leaf-roundtrip limit.",
    ),
    "diskMountNoatime": _g(
        HEURISTIC, "",
        "Data mount lacks noatime. This is a Linux I/O tuning heuristic, not a "
        "published SingleStore requirement.",
    ),
    "diskMountDiscard": _g(
        HEURISTIC, "",
        "SSD data mount lacks discard. Online discard is a Linux storage "
        "tuning choice, not a published SingleStore requirement.",
    ),
    "partitionCoreRatio": _g(
        HEURISTIC, "",
        "Total partitions exceed eight per reported CPU core. The 8:1 alert "
        "point is a Sniffer capacity heuristic, not a SingleStore requirement.",
    ),
    "tcpKeepalive": _g(
        HEURISTIC, "",
        "TCP keepalive differs from Sniffer's 300/30/5 operational profile. "
        "SingleStore system requirements do not publish these values.",
    ),

    # ── Versions / license / permissions ────────────────────────────
    "memsqlVersions": _g(
        TOOLBOX, SDBCHECK,
        "Deploying the same version of SingleStore across all hosts and nodes "
        "is recommended (sdb-report check 'memsqlVersions'). Sniffer reports "
        "the observed versions; mixed versions alone do not show that an "
        "upgrade is in progress.",
    ),
    "versionHashes": _g(
        TOOLBOX, SDBCHECK,
        "Confirms that a SingleStore version is a General Availability (GA) "
        "release (sdb-report check 'versionHashes'). Sniffer flags versions "
        "tagged rc, beta or preview. GA status is not vendor EOL or upgrade "
        "eligibility.",
    ),
    "validLicense": _g(
        OBSERVED, "",
        "License validity/expiry read directly from the bundle's license "
        "metadata.",
    ),
    "installedPermissions": _g(
        OBSERVED, SYSREQ,
        "Install/data directory ownership and permissions evaluated from the "
        "bundle.",
    ),
    "syncCnfVariables": _g(
        OBSERVED, "",
        "memsql.cnf variable drift across nodes evaluated from the bundle.",
    ),
    "interpreterMode": _g(
        HEURISTIC, "",
        "Interpreter/codegen mode advisory; interpreter mode is slower than "
        "compiled execution. Operational advisory.",
    ),
    "defaultVariables": _g(
        HEURISTIC, "",
        "Notable engine variables left at defaults. Operational advisory.",
    ),

    # ── Security checklist (Toolbox sdbHC*, excluded by default in sdb-report) ──
    "sdbHCAdvancedHDFSPipelineFeatures": _g(
        TOOLBOX, SDBCHECK,
        "advanced_hdfs_pipelines should be ON when HDFS pipelines are used.",
    ),
    "sdbHCAesDefaultEncryptionMode": _g(
        TOOLBOX, SDBCHECK,
        "aes_default_encryption_mode should use a recommended AES-256 mode.",
    ),
    "sdbHCAuditlogDiskSync": _g(
        TOOLBOX, SDBCHECK,
        "auditlog_disk_sync should be ON for durable audit persistence.",
    ),
    "sdbHCAuditlogLevel": _g(
        TOOLBOX, SDBCHECK,
        "auditlog_level should not be OFF.",
    ),
    "sdbHCAuditlogRetentionPeriod": _g(
        DOCUMENTED, AUDIT_LOGGING,
        "auditlog_retention_period=0 means there is no time-based expiry. "
        "A size cap can still apply.",
    ),
    "sdbHCAuditlogsDir": _g(
        TOOLBOX, SDBCHECK,
        "auditlogsdir should be outside the SingleStore datadir.",
    ),
    "sdbHCBindAddress": _g(
        TOOLBOX, SDBCHECK,
        "bind_address should not be left at an unrestricted default (0.0.0.0/*).",
    ),
    "sdbHCDedicatedAdminConnections": _g(
        TOOLBOX, SDBCHECK,
        "Dedicated admin connections should be configured.",
    ),
    "sdbHCDefaultPort": _g(
        TOOLBOX, SDBCHECK,
        "Review use of well-known default ports (3306/3307).",
    ),
    "sdbHCDefaultUserRequireSSL": _g(
        TOOLBOX, SDBCHECK,
        "default_user_require_ssl should be ON.",
    ),
    "sdbHCEnableWASM": _g(
        TOOLBOX, SDBCHECK,
        "enable_wasm / Code Engine should be OFF unless required.",
    ),
    "sdbHCEncryptedBlockDevice": _g(
        TOOLBOX, SDBCHECK,
        "SingleStore data should be on encrypted block devices. Sniffer has "
        "not assessed this: lsblk shows LUKS/dm-crypt but not cloud-volume or "
        "self-encrypting drive encryption, so a missing marker proves nothing.",
    ),
    "sdbHCEngineVersion": _g(
        TOOLBOX, SDBCHECK,
        "Engine version should meet security checklist expectations.",
    ),
    "sdbHCFailedLoginAttemptLockoutPolicy": _g(
        TOOLBOX, SDBCHECK,
        "Failed-login lockout policy should be enforced for all users.",
    ),
    "sdbHCLicenseVisibility": _g(
        TOOLBOX, SDBCHECK,
        "license_visibility should hide license-related SHOW output.",
    ),
    "sdbHCNetworkAccess": _g(
        TOOLBOX, SDBCHECK,
        "Network access should be restricted to necessary hosts. Sniffer has "
        "not assessed this: firewall and routing reachability is not in a "
        "Cluster Report; the bind_address setting is judged by sdbHCBindAddress.",
    ),
    "sdbHCPasswordPolicy": _g(
        TOOLBOX, SDBCHECK,
        "Password policy variables should enforce a strong minimum length.",
    ),
    "sdbHCReplicationTlsOnly": _g(
        DOCUMENTED, ENGINE_VARS,
        "With TLS configured, node_replication_ssl_only=OFF permits TLS on both "
        "intra-cluster and cross-cluster replication links. ON limits TLS to "
        "cross-cluster replication and takes effect at node startup. Configured "
        "scope is not proof that replication traffic is encrypted.",
    ),
    "sdbHCResourceLimits": _g(
        TOOLBOX, SDBCHECK,
        "OS resource limits should match SingleStore recommendations.",
    ),
    "sdbHCReviewTlsConfig": _g(
        TOOLBOX, SDBCHECK,
        "TLS cert/key/CA should be fully configured on all nodes.",
    ),
    "sdbHCRoleBasedAccessControl": _g(
        TOOLBOX, SDBCHECK,
        "RBAC should be enforced at the database level.",
    ),
    "sdbHCRootPassword": _g(
        TOOLBOX, SDBCHECK,
        "root should have a secure non-empty password.",
    ),
    "sdbHCRowLevelSecurity": _g(
        TOOLBOX, SDBCHECK,
        "Row-level security can be enabled for sensitive workloads.",
    ),
    "sdbHCSecureFilePriv": _g(
        TOOLBOX, SDBCHECK,
        "secure_file_priv should be set to a directory not used by "
        "SingleStore. NULL (the default) or empty means unrestricted. When "
        "local_file_system_access_restricted is ON it takes precedence and "
        "secure_file_priv is not evaluated.",
    ),
    "sdbHCServiceAccount": _g(
        TOOLBOX, SDBCHECK,
        "memsqld must not run as root.",
    ),
    "sdbHCSslFilesAndDatadirPermissions": _g(
        TOOLBOX, SDBCHECK,
        "SSL files and datadir must have restricted permissions.",
    ),
    "sdbHCSyncPermissions": _g(
        TOOLBOX, SDBCHECK,
        "sync_permissions should be ON across the cluster.",
    ),
    "sdbHCTlsCertKey": _g(
        TOOLBOX, SDBCHECK,
        "ssl_cert and ssl_key must be configured (TLS enabled).",
    ),
    "sdbHCTlsFipsMode": _g(
        TOOLBOX, SDBCHECK,
        "ssl_fips_mode should be enabled where FIPS is required.",
    ),
    "sdbHCUnnecessaryDefaultUsers": _g(
        TOOLBOX, SDBCHECK,
        "Unnecessary default users (e.g. dashboard@%) should be absent.",
    ),
    "sdbHCUserAuthentication": _g(
        TOOLBOX, SDBCHECK,
        "User authentication methods should meet policy (no legacy plugins).",
    ),
    "sdbHChttpAPI": _g(
        TOOLBOX, SDBCHECK,
        "HTTP Data API endpoints should be disabled unless necessary.",
    ),

    # ── Observability / collection gaps (observed) ──────────────────
    "logCoverageGap": _g(
        OBSERVED, "",
        "Gaps between first/last tracelog timestamps observed across nodes.",
    ),
    "collectionErrors": _g(
        OBSERVED, "",
        "Collection errors present in the bundle's collection metadata.",
    ),
    "dmesgCollectorUnavailable": _g(
        OBSERVED, "",
        "dmesg output missing/empty for one or more nodes in the bundle.",
    ),
    "pipelineErrorAnalysis": _g(
        OBSERVED, "",
        "Pipeline error rows observed in pipeline metadata.",
    ),
    "whitespacesInObjectName": _g(
        OBSERVED, "",
        "Object names containing whitespace observed in schema metadata.",
    ),
    "opsProcesses": _g(
        OBSERVED, "",
        "SingleStore Ops process observed in ps output.",
    ),
}


def get_grounding(checker_id: str) -> dict:
    """Return grounding metadata for a checker.

    Falls back to an ``observed`` basis for checkers without an explicit entry
    (e.g. dynamically named ones like ``pressureEvents_*``), which is the
    honest default: those findings are derived directly from bundle evidence.
    """
    entry = GROUNDING.get(checker_id)
    if entry:
        return entry
    if checker_id.startswith("pressureEvents_"):
        return _g(
            OBSERVED, "",
            "Hourly count of a specific pressure pattern (ETIMEDOUT, fsync "
            "behind, retry stall, etc.) matched directly in the tracelogs.",
        )
    return _g(
        OBSERVED, "",
        "Derived directly from report evidence; no fixed threshold applied.",
    )


def resolve_doc_link(checker_id: str, provided: str) -> str:
    """Choose the best documentation link for a finding.

    Uses the caller-provided link when it is specific; otherwise falls back to
    the checker's grounded source. Generic/placeholder links are treated as
    'no link' so we never surface an unhelpful bare domain.
    """
    provided = (provided or "").strip()
    if provided and provided not in GENERIC_DOC_LINKS:
        return provided
    return get_grounding(checker_id).get("source", "")
