"""Agent time accounting and conservative, chronological PERT comparisons."""
from datetime import datetime
from statistics import mean, median


def measure(start, end, events, *, live=False):
    """Count the union of explicit waits, including nested approval requests."""
    previous = datetime.fromisoformat(start)
    depth = {"approval": 0, "wait": 0}
    active = waiting = approval = 0.0
    valid = True
    changes = {"approval_requested": ("approval", 1), "approval_resolved": ("approval", -1),
               "wait_started": ("wait", 1), "wait_ended": ("wait", -1)}
    for kind, stamp in [*events, ("finish", end)]:
        now = datetime.fromisoformat(stamp)
        seconds = (now - previous).total_seconds()
        if seconds < 0:
            return {"valid": False, "reason": "clock moved backwards"}
        if depth["approval"]:
            approval += seconds
        elif depth["wait"]:
            waiting += seconds
        else:
            active += seconds
        if kind in changes:
            key, delta = changes[kind]
            depth[key] += delta
            if depth[key] < 0:
                valid = False
                depth[key] = 0
        previous = now
    if live:
        return dict(active_seconds=active, wait_seconds=waiting, approval_seconds=approval,
                    elapsed_seconds=active + waiting + approval, valid=valid,
                    waiting=bool(any(depth.values())))
    return dict(active_seconds=active, wait_seconds=waiting, approval_seconds=approval,
                elapsed_seconds=active + waiting + approval,
                valid=valid and not any(depth.values()))


def recommend(samples, baseline):
    """Use a fixed training window and later, disjoint validation window."""
    ordered = sorted(samples, key=lambda row: row[0])
    result = dict(sample_count=len(ordered), pert_hours=baseline, recommended_hours=baseline,
                  factor=1.0, reason="insufficient_history")
    if len(ordered) < 12:
        return result
    split = len(ordered) * 2 // 3
    train, test = ordered[:split], ordered[split:]
    factor = min(2.0, max(0.5, median(actual / pred for _, pred, actual in train)))
    base_error = mean(abs(actual - pred) for _, pred, actual in test)
    adjusted = mean(abs(actual - pred * factor) for _, pred, actual in test)
    result.update(training_count=len(train), validation_count=len(test),
                  pert_mae_hours=base_error, candidate_mae_hours=adjusted,
                  candidate_factor=factor, reason="no_clear_improvement")
    if base_error > 0 and adjusted <= 0.9 * base_error:
        result.update(factor=factor, recommended_hours=baseline * factor,
                      reason="lower_validation_error")
    return result
