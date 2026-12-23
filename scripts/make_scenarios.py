"""Writes the labeled scenarios. Edit dev freely; do not tune rules against heldout."""
import json
from pathlib import Path

# cause: (metric, bad, healthy, dev log, heldout log, paraphrase the rules do not know)
C = {
 "db_pool_exhaustion": ("db_pool_pct", 99, 30, "pool timeout acquiring connection", "DB pool timeout in /pay", "no free database connections"),
 "memory_pressure": ("memory_pct", 96, 40, "OutOfMemory in worker", "java.lang.OutOfMemoryError", "container killed for exceeding RAM"),
 "queue_backlog": ("queue_depth", 5000, 20, "consumer lag rising", "high consumer lag on orders", "messages piling up unprocessed"),
 "downstream_latency": ("downstream_p95_ms", 4000, 120, "upstream timeout from payments", "upstream timeout calling inventory", "payments dependency responding slowly"),
 "deployment_regression": ("error_rate_since_deploy_pct", 12, 0.2, "exceptions began after deploy 42", "NullPointer after deploy v7", "errors started with the new release"),
 "traffic_spike": ("request_rate_x", 6, 1, "rate limit hit for clients", "global rate limit exceeded", "sudden surge of requests"),
}


def scenario(sid, label, logs=(), metrics=(), duplicate=False):
    ev = [dict(kind="alert", name="5xx_rate")]
    ev += [dict(kind="log", name="app", message=x) for x in logs]
    ev += [dict(kind="metric", name=n, value=v) for n, v in metrics]
    ev = [dict(id=f"{sid}-E{i}", source="synthetic", **e) for i, e in enumerate(ev, 1)]
    return dict(label=label, duplicate=duplicate, incident=dict(
        id=sid, service="checkout", environment="prod", severity="high",
        started_at="2026-01-10T10:00:00Z", evidence=ev))


for split, col in (("dev", 3), ("heldout", 4)):
    out = []
    for n, (cause, c) in enumerate(C.items()):
        sid, bad, good = f"{split}-{n}", (c[0], c[1]), (c[0], c[2])
        out.append(scenario(f"{sid}a", cause, [c[col]], [bad]))
        kind = (n + col) % 3
        if kind == 0:    # paraphrased log: still the same true cause
            out.append(scenario(f"{sid}b", cause, [c[5]], [bad]))
        elif kind == 1:  # metric contradicts the log
            out.append(scenario(f"{sid}b", "inconclusive", [c[col]], [good]))
        else:            # log only
            out.append(scenario(f"{sid}b", "inconclusive", [c[col]]))
    db, mem = C["db_pool_exhaustion"], C["memory_pressure"]
    out.append(scenario(f"{split}-none", "inconclusive"))
    out.append(scenario(f"{split}-two", "inconclusive", [db[col], mem[col]],
                        [(db[0], db[1]), (mem[0], mem[1])]))
    out.append(scenario(f"{split}-dup", "duplicate", [db[col]], [(db[0], db[1])], True))
    Path(f"data/eval/{split}.json").write_text(json.dumps(out, indent=1))
    print(split, len(out))
