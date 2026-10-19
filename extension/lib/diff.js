// Change detection, ported from ProductionDocketSearcher._store_case.
export const FIELD_CHANGES = [
  ["style", "style"], ["case_type", "case_type"], ["status", "status"],
  ["filed_date", "filed_date"], ["location", "location"], ["judge", "judge"],
];

/**
 * Differences between the stored snapshot (`old`, or null) and the case as just
 * seen (`next`, normalised). The baseline run records none. A case not seen
 * before is NEW_CASE with an empty old value; otherwise every scalar change in
 * order, then EVENTS.
 */
export function diffCase(old, next, caseNumber, baseline) {
  if (baseline) return [];
  if (!old) return [{ change_type: "new_case", old_value: "", new_value: caseNumber }];
  const changes = FIELD_CHANGES
    .filter(([key]) => old[key] !== next[key])
    .map(([key, type]) => ({ change_type: type, old_value: old[key], new_value: next[key] }));
  if (old.events_json !== next.events_json) {
    changes.push({ change_type: "events", old_value: old.events_json, new_value: next.events_json });
  }
  return changes;
}

/** A one-line account of a recorded change, for the UI (EVENTS values are JSON arrays of events). */
export function describeChange(change) {
  const { change_type: type, old_value: before, new_value: after } = change;
  if (type === "new_case") return "New case";
  if (type !== "events") return `${type.replace("_", " ")}: ${before || "(blank)"} → ${after || "(blank)"}`;
  let oldEvents = [], newEvents = [];
  try { oldEvents = JSON.parse(before || "[]"); newEvents = JSON.parse(after || "[]"); } catch { return "events changed"; }
  const known = new Set(oldEvents.map((e) => `${e.index}|${e.description}`));
  const added = newEvents.filter((e) => !known.has(`${e.index}|${e.description}`));
  const removed = oldEvents.length - (newEvents.length - added.length);
  const parts = added.map((e) => `${e.event_date || "undated"} ${e.description}`.trim());
  if (removed > 0) parts.push(`${removed} event(s) no longer listed`);
  return parts.length ? `${added.length} new event(s): ${parts.join("; ")}` : "events changed";
}
