"""Return poll health without addresses, identifiers or household readings."""


async def async_get_config_entry_diagnostics(hass, entry):
    coordinator = entry.runtime_data
    return {
        "changes_allowed": bool(coordinator.client.enabled),
        "interval": coordinator.interval,
        "grouped": coordinator.client.grouped,
        "requests": coordinator.client.requests,
        "full_polls": coordinator.full_polls,
        "recent_reads": list(coordinator.recent_reads),
        "last_poll_ok": coordinator.last_update_success and not coordinator.failures,
        "holding_readings": coordinator.holding_readings,
        "held_polls": coordinator.held_polls,
        "backoff_seconds": coordinator.update_interval.total_seconds(),
        "successful_polls": coordinator.successful_polls,
        "failed_polls": coordinator.failed_polls,
        "retries": coordinator.client.retries,
        "damaged_frames": coordinator.client.damaged_frames,
        "busy_responses": coordinator.client.busy_responses,
        "busy_recoveries": coordinator.client.busy_recoveries,
        "unsupported_blocks": sorted(coordinator.client.unsupported),
        "missing_fields": sorted(
            k for k, v in (coordinator.data or {}).items() if v is None
        ),
    }
