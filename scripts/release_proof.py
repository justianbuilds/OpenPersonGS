"""Cryptographically bind PLYs, full QA sweep, single-file viewer payloads, and headless browser audits."""
import base64
import gzip
import hashlib
import io
import json
import mmap
from pathlib import Path

from gaussian_ply import digest, require


def camera_equal(wanted, rendered):
    def core(x):
        out = {k: x[k] for k in ("center", "span")}
        out["pitch"] = x.get("pitch", 0)
        if "aspect" in x:
            out["aspect"] = x["aspect"]
        return out

    def signature(c):
        full = core(c)
        for k in ("radius", "pivot", "front_yaw", "pitches", "yaws"):
            full[k] = c.get(k)
        full["details"] = []
        for d in c.get("details", []):
            detail = core(d)
            for k in ("key", "yaws", "replay_yaws", "replay_seconds"):
                detail[k] = d.get(k)
            detail["yaw"] = d.get("yaw", d["yaws"][0])
            full["details"].append(detail)
        return full

    return signature(wanted) == signature(rendered)


def inspect_sweep(sweep, subject, subject_hash, ordered, size, planned=None):
    require(sweep["mode"] == "full", "Quick sweep cannot replace a full degree-by-degree QA sweep")
    require(
        sweep["config_sha256"] == subject_hash
        and sweep["task"] == subject["task"]
        and sweep["source_sha256"] == subject["source_sha256"],
        "Sweep config hash or project metadata mismatch",
    )
    spec = subject["camera"]
    require(sweep["camera"] == spec and sweep["resolution"] == size, "Sweep camera or resolution differs from delivery")
    require(
        [(m["sha256"], m["points"], m["degree"]) for m in sweep["models"]] == ordered,
        "Sweep models do not match delivered PLY order, hash, count, or SH degree",
    )
    bands = sweep["orbits"]
    require(
        bands and [o["pitch"] for o in bands] == spec["pitches"] and len(set(spec["pitches"])) == len(bands),
        "Sweep did not cover all declared pitch bands",
    )
    alerts, margins = [], []
    for band in bands:
        rows = band["measurements"]
        require([r["yaw"] for r in rows] == list(range(360)), "Sweep yaw coverage missing, duplicated, or out of order")
        for row in rows:
            if row.get("empty") or row["isolated_px"] or row["border_px"]:
                alerts.append([row["yaw"], band["pitch"]])
            if not row.get("empty"):
                require(row["area"] > 0 and len(row["margin"]) == 4 and min(row["margin"]) >= 0, "Invalid sweep row stats")
                margins.append(row["margin"])
    require(margins and sweep["review_yaw_pitch"] == alerts, "Sweep alert summary disagrees with per-degree measurements")
    minimum = list(map(min, zip(*margins)))
    require(minimum == sweep["min_margin"], "Reported min_margin disagrees with raw measurements")
    expected = [(d.get("key", i + 1), angle) for i, d in enumerate(spec.get("details", [])) for angle in d["yaws"]]
    require([(d["key"], a) for d in sweep["details"] for a in d["yaws"]] == expected, "Incomplete detail camera coverage")
    checks, missed = [], []
    require(
        [p["config"] for p in sweep["probes"]] == (planned or []),
        "Sweep probes differ from --probes config",
    )
    declared = {r["probe"] for r in subject.get("risk_views", []) if isinstance(r, dict) and r.get("probe")}
    require(declared.issubset({p["key"] for p in planned or []}), "Missing probe declared in subject risk_views")
    for item in sweep["probes"]:
        config, results = item["config"], item["results"]
        n = len(config["pitches"]) * len(config["yaws"])
        require(
            [r["sha256"] for r in results] == [m[0] for m in ordered] and n and all(r["views"] == n for r in results),
            "Probe model hashes or view counts mismatched",
        )
        if config["type"] == "motion":
            for r in results:
                require(
                    [z["pitch"] for z in r["motion"]] == config["pitches"]
                    and all(len(z["diff"]) + 1 == len(config["yaws"]) for z in r["motion"]),
                    "Motion continuity probe missing frames",
                )
        else:
            if config.get("expect_before_hit") and (len(results) != 2 or not results[0]["hits"]):
                missed.append(config["key"])
            for r in results:
                pairs = [(h["yaw"], h["pitch"]) for h in r["hits"]]
                require(
                    len(pairs) == len(set(pairs))
                    and all(x in config["yaws"] and y in config["pitches"] for x, y in pairs),
                    "Component probe hit coordinates duplicated or out of range",
                )
        checks.append(
            dict(
                key=config["key"],
                type=config["type"],
                views=n,
                hits=[len(r["hits"]) for r in results] if config["type"] == "component" else None,
            )
        )
    return dict(
        views=len(bands) * 360,
        resolution=size,
        min_margin=minimum,
        alerts=alerts,
        local_views=len(expected),
        probes=checks,
        before_not_reproduced=missed,
    )


def embedded(page, name, kind):
    head = f'<script id="{name}" type="application/{kind}">'.encode()
    start = page.find(head)
    require(start >= 0 and page.find(head, start + len(head)) < 0, f"Viewer missing or duplicate <script id='{name}'>")
    start += len(head)
    end = page.find(b"</script>", start)
    require(end > start, f"Viewer <script id='{name}'> payload truncated")
    return page[start:end]


def inspect_viewer(path, config):
    # Decompress embedded KSplat blobs directly from the single-file HTML and verify SHA-256 against build manifest.
    result = []
    with path.open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as page:
        require(json.loads(embedded(page, "config", "json")) == config, "Viewer embedded config differs from build log")
        require(config["encoding"] == "gzip", "Only gzip-packed single-file viewers are supported")
        if len(config["models"]) == 1:
            require(page.find(b'<script id="second"') < 0, "Single-model viewer contains unexpected second payload")
        for name, model in zip(("model", "second"), config["models"]):
            raw = base64.b64decode(embedded(page, name, "octet-stream"), validate=True)
            require(len(raw) == model["payload_bytes"], f"Compressed byte length mismatch for {name}")
            h = hashlib.sha256()
            with gzip.GzipFile(fileobj=io.BytesIO(raw), mode="rb") as z:
                for chunk in iter(lambda: z.read(1 << 20), b""):
                    h.update(chunk)
            require(h.hexdigest() == model["packed_sha256"], f"Decompressed KSplat hash mismatch for {name}")
            require(0 < model["packed_count"] <= model["count"], f"Invalid packed splat count for {name}")
            result.append(dict(sha256=h.hexdigest(), packed_count=model["packed_count"]))
    return result


def inspect_site(files, site, review, config):
    folder = Path(files["viewer"]["path"]).parent
    meta, entries, page = site["meta"], site["files"], site["output"]
    require(
        all(meta[k] == config[k] for k in ("task", "models", "source", "sh", "labels")),
        "Overview page metadata differs from viewer build",
    )
    require(
        review["ok"] is True
        and review["offline"] is True
        and not review["errors"]
        and not review["requests"]
        and review["sha256"] == page["sha256"],
        "Overview browser audit failed or targeted a different file",
    )
    require([c["key"] for c in review["chapters"]] == [c["key"] for c in meta["chapters"]], "Incomplete chapter audit")
    for key in ("viewer", "ply", "orbit", "compare", "orbit_hq"):
        if key == "orbit_hq" and "orbit-4k.mp4" not in entries and key not in files:
            continue
        require(
            key in files and entries.get(Path(files[key]["path"]).name, {}).get("sha256") == files[key]["sha256"],
            f"Overview page references a different {key} file",
        )
    for name, item in [(page["name"], page), *entries.items()]:
        path = (folder / name).resolve()
        require(
            folder in path.parents and path.is_file() and path.stat().st_size == item["bytes"] and digest(path) == item["sha256"],
            f"Overview asset modified after verification: {name}",
        )
    return dict(index=page["name"], sha256=page["sha256"], assets=len(entries), chapters=len(meta["chapters"]))


def check(report):
    files = report["files"]

    def read(key):
        return json.loads(Path(files[key]["path"]).read_text(encoding="utf-8-sig"))

    subject, sweep, build, review = map(read, ("subject", "sweep", "build", "viewer_review"))
    cfg, output = build["config"], build["output"]
    ordered = [(files[k]["sha256"], report[k]["count"], report[k]["degree"]) for k in ("before", "ply") if k in files]
    require(len(set(ordered)) == len(ordered), "Baseline A and candidate B models are identical")
    require(
        report["viewer_source"] == "matched"
        and subject["source_sha256"] == files["source"]["sha256"] == cfg["source"]["sha256"] == review["source"]["hash"],
        "Source image hash disagrees across subject, build, and browser audit",
    )
    require(subject["task"] == cfg["task"] == review["task"] and cfg["scope"] == subject["scope"], "Task or scope mismatch")
    versions = subject.get("modules", {}).get("versions", {})
    for key, model in (("B_sha256", ordered[-1]), ("A_sha256", ordered[0] if len(ordered) > 1 else None)):
        if versions.get(key):
            require(model and versions[key] == model[0], f"Subject {key} does not match delivered PLY")
    require([(m["sha256"], m["count"], m["degree"]) for m in cfg["models"]] == ordered, "Viewer model list or A/B order mismatch")
    require(camera_equal(subject["camera"], cfg["camera"]), "Viewer camera spec differs from subject.json")
    require(
        files["viewer"]["sha256"] == output["sha256"] == review["sha256"] and files["viewer"]["size"] == output["bytes"],
        "Viewer file hash or size disagrees with build/review logs",
    )
    require(
        review["ok"] is True
        and review["offline"] is True
        and not review["errors"]
        and not review["requests"]
        and review["models"] == cfg["models"],
        "Headless viewer verification failed or targeted a different model",
    )
    if len(ordered) > 1:
        require(review["repeat"]["maxDiff"] <= 2 and review["repeat"]["meanDiff"] < 0.01, "B->A->B view did not reproduce identically")
    messages = list(review.get("warnings", []))
    if cfg["sh"] < max(m[2] for m in ordered):
        messages.append("Viewer quantized down to a lower SH degree than raw PLY; document visual diff")
    if cfg["sh"] > 0 and not review.get("gloss", {}).get("maxDiff", 0):
        messages.append("Directional sheen toggle (G) showed no pixel change on default gloss_key")
    orbit = report["videos"]["orbit"]
    size = [orbit["width"], orbit["height"]]
    planned = None
    if "probes" in files:
        from sweep import parse_probes
        planned = parse_probes(Path(files["probes"]["path"]), size, subject)
    stats = inspect_sweep(sweep, subject, files["subject"]["sha256"], ordered, size, planned)
    site = None
    if "site_build" in files:
        site_review = read("site_review")
        site = inspect_site(files, read("site_build"), site_review, cfg)
        messages.extend(site_review.get("warnings", []))
    if stats["alerts"] or any(p["hits"] and p["hits"][-1] for p in stats["probes"]):
        messages.append("Candidate triggered orbit or probe alerts; visually inspect flagged angles")
    if stats["before_not_reproduced"]:
        messages.append("Targeted probe failed to reproduce baseline A defect; verify anchor/threshold")
    return dict(
        task=subject["task"],
        model_sha256=ordered[-1][0],
        sweep=stats,
        review=messages,
        site=site,
        packed=inspect_viewer(Path(files["viewer"]["path"]), cfg),
        scope="Cryptographically verifies artifact manifests, KSplat payloads, and offline audits; subjective visual fidelity still requires human review.",
    )
